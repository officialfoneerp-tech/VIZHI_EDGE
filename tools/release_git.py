#!/usr/bin/env python3
"""Bounded, verified git commit/push with rebase-conflict safety (V16.1).

The audited report job computed `HEAD` once, before any rebase; ignored the
exit code of `fetch`/`rebase`; could push from a conflicted rebase; and
verified only that the file *name* existed on the remote, not its content.
This module fixes all four:

* every git command's exit code is checked and recorded;
* `HEAD` is recalculated after every successful rebase;
* a failed rebase is aborted and never pushed;
* fetches, pushes and remote queries have bounded timeouts and the retry loop
  is bounded;
* the remote SHA must equal the local `HEAD` **and** the reported file's blob
  must be byte-identical to the local one.

No credentials are read, written or logged.
"""
import hashlib
import json
import os
import subprocess
import time

DEFAULT_TIMEOUT_S = 120
DEFAULT_RETRIES = 3


class GitError(RuntimeError):
    """A git operation failed in a way the caller must report, not ignore."""


def run_git(repo, args, timeout=DEFAULT_TIMEOUT_S, env=None):
    """Run one git command and always return a structured result."""
    full_env = dict(os.environ, GIT_TERMINAL_PROMPT='0',
                    GIT_ASKPASS='true')
    if env:
        full_env.update(env)
    cmd = ['git', '-C', str(repo), *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, env=full_env)
        return {'cmd': args, 'rc': proc.returncode,
                'stdout': proc.stdout, 'stderr': proc.stderr,
                'timeout': False}
    except subprocess.TimeoutExpired as exc:
        return {'cmd': args, 'rc': None,
                'stdout': (exc.stdout or ''), 'stderr': (exc.stderr or ''),
                'timeout': True,
                'error': f'timed out after {timeout}s'}


def blob_sha(repo, rev_path):
    result = run_git(repo, ['rev-parse', rev_path])
    if result['rc'] != 0:
        return None
    return result['stdout'].strip() or None


def local_file_sha(repo, path):
    full = os.path.join(str(repo), path)
    try:
        with open(full, 'rb') as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None


def verify_remote(repo, branch, expected_sha, path=None, remote='origin',
                  timeout=DEFAULT_TIMEOUT_S):
    """Verify remote SHA and (optionally) the exact content at `path`."""
    out = {'verified': False, 'branch': branch, 'expected_sha': expected_sha}
    fetch = run_git(repo, ['fetch', remote], timeout=timeout)
    out['fetch_rc'] = fetch['rc']
    if fetch['rc'] != 0:
        out['error'] = f"git fetch failed: {(fetch['stderr'] or '')[-300:]}"
        return out
    remote_ref = f'{remote}/{branch}'
    listing = run_git(repo, ['ls-remote', remote, f'refs/heads/{branch}'],
                      timeout=timeout)
    out['ls_remote_rc'] = listing['rc']
    remote_sha = (listing['stdout'].split()[0]
                  if listing['stdout'].split() else None)
    out['remote_sha'] = remote_sha
    out['head_matches_remote'] = bool(expected_sha) and remote_sha == expected_sha
    content_ok = True
    if path:
        # Compare the file the job actually wrote with the blob on the remote:
        # a stale commit that names the right file is not the right report.
        local = local_file_sha(repo, path)
        remote_blob = blob_sha(repo, f'{remote_ref}:{path}')
        out['local_sha256'] = local
        out['remote_blob'] = remote_blob
        out['remote_sha256'] = (
            hashlib.sha256(subprocess.run(
                ['git', '-C', str(repo), 'cat-file', 'blob',
                 f'{remote_ref}:{path}'], capture_output=True).stdout
            ).hexdigest() if remote_blob else None)
        content_ok = bool(local) and local == out['remote_sha256']
    out['content_matches'] = content_ok
    out['verified'] = (out['head_matches_remote'] and content_ok
                       and listing['rc'] == 0)
    return out


def commit_and_push(repo, paths, message, branch, *, push=True,
                    retries=DEFAULT_RETRIES, network_timeout=DEFAULT_TIMEOUT_S,
                    command_timeout=60, verify_path=None, remote='origin',
                    sleep=time.sleep):
    """Commit `paths`, push to `branch`, and verify SHA + content.

    `push=False` commits (if staged changes exist) and returns without any
    network operation, which is what offline tests and dry runs use.
    """
    out = {'branch': branch, 'attempts': [], 'pushed': False,
           'verified': False, 'errors': []}
    add = run_git(repo, ['add', *[str(p) for p in paths]],
                  timeout=command_timeout)
    out['add_rc'] = add['rc']
    if add['rc'] != 0:
        out['errors'].append(f"git add failed: {(add['stderr'] or '')[-300:]}")
        out['commit'] = 'not-attempted'
        return out
    staged = run_git(repo, ['diff', '--cached', '--quiet'],
                     timeout=command_timeout)
    out['staged_rc'] = staged['rc']
    if staged['rc'] == 0:
        out['commit'] = 'nothing-to-commit'
    elif staged['rc'] == 1:
        commit = run_git(repo, ['commit', '-m', message],
                         timeout=command_timeout)
        out['commit_rc'] = commit['rc']
        out['commit'] = 'ok' if commit['rc'] == 0 else 'failed'
        if commit['rc'] != 0:
            out['errors'].append(
                f"git commit failed: {(commit['stderr'] or '')[-400:]}")
            return out
    else:
        out['commit'] = 'inspection-failed'
        out['errors'].append(
            f"git diff --cached failed: {(staged['stderr'] or '')[-300:]}")
        return out
    head = run_git(repo, ['rev-parse', 'HEAD'], timeout=command_timeout)
    out['head_rc'] = head['rc']
    out['head'] = head['stdout'].strip() if head['rc'] == 0 else None
    if not out['head']:
        out['errors'].append('could not read HEAD after commit')
        return out
    if not push:
        out['verified_partial'] = True
        return out
    for attempt in range(1, int(retries) + 1):
        attempt_out = {'attempt': attempt}
        pushed = run_git(repo, ['push', remote, f'HEAD:{branch}'],
                         timeout=network_timeout)
        attempt_out.update({'push_rc': pushed['rc'],
                            'rc': pushed['rc'],
                            'timed_out': pushed['timeout']})
        if pushed['rc'] == 0:
            attempt_out['ok'] = True
            out['attempts'].append(attempt_out)
            out['pushed'] = True
            break
        attempt_out['push_error'] = (pushed['stderr']
                                     or pushed['stdout'] or '')[-500:]
        # A rejected push may mean the remote moved. Integrate it, but only
        # when the rebase is clean; never push from a conflicted rebase.
        fetch = run_git(repo, ['fetch', remote], timeout=network_timeout)
        attempt_out['fetch_rc'] = fetch['rc']
        if fetch['rc'] != 0:
            attempt_out['fetch_error'] = (fetch['stderr'] or '')[-300:]
            out['attempts'].append(attempt_out)
            sleep(min(2 * attempt, 6))
            continue
        rebase = run_git(repo, ['rebase', f'{remote}/{branch}'],
                         timeout=network_timeout)
        attempt_out['rebase_rc'] = rebase['rc']
        if rebase['rc'] != 0:
            abort = run_git(repo, ['rebase', '--abort'],
                            timeout=command_timeout)
            attempt_out['rebase_abort_rc'] = abort['rc']
            attempt_out['rebase_error'] = (rebase['stderr']
                                           or '')[-400:]
            out['rebase_conflict'] = True
            out['errors'].append(
                'rebase conflict; aborted and nothing was pushed')
            out['attempts'].append(attempt_out)
            break
        # A successful rebase rewrites HEAD: recalculate it.
        rebased_head = run_git(repo, ['rev-parse', 'HEAD'],
                               timeout=command_timeout)
        if rebased_head['rc'] != 0:
            out['errors'].append('could not read HEAD after rebase')
            out['attempts'].append(attempt_out)
            break
        out['head'] = rebased_head['stdout'].strip()
        attempt_out['head_after_rebase'] = out['head']
        out['attempts'].append(attempt_out)
        sleep(min(2 * attempt, 6))
    verification = verify_remote(repo, branch, out['head'], path=verify_path,
                                 remote=remote, timeout=network_timeout)
    out['verification'] = verification
    out['verified'] = bool(out['pushed'] and verification['verified'])
    if not out['verified']:
        if not out['pushed']:
            out['errors'].append('push did not succeed within the retry budget')
        else:
            out['errors'].append(
                'remote SHA/content verification failed')
    return out


def dump(result, path=None):
    text = json.dumps(result, indent=2, default=str)
    if path:
        tmp = f'{path}.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            fh.write(text + '\n')
        os.replace(tmp, path)
    return text
