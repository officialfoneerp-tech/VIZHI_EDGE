"""Service restart guard (V14, audit M2).

The V13 audit found an undocumented coordinated restart that touched
`vizhi-c2-paper` at 06:30:02Z, contrary to the deployment runbook. C2 is an
independent research paper engine: stopping it destroys nothing, but it makes
its forward evidence discontinuous and it is explicitly out of scope for every
staging deployment.

Nothing in this repository may stop or restart a protected unit. This module is
the single place that knows the allow-list, and every code path that shells out
to `systemctl` for a state change goes through `guard()` first.

The guard is fail-closed:

* a unit not in `STAGING_UNITS` is refused;
* a protected unit is refused even if it were added to the list by mistake;
* wildcards, `--all`, patterns and empty names are refused.

Read-only queries (`is-active`, `show`, `status`) are allowed for any unit:
monitoring must be able to observe a protected service.
"""
from __future__ import annotations

STAGING_UNITS = ('vizhi-staging-engine', 'vizhi-staging-web',
                 'vizhi-stability-monitor',
                 'vizhi-stability-monitor-check')

PROTECTED_UNITS = ('vizhi-c2-paper', 'vizhi-demo-funding',
                   'vizhi-edge-web', 'tradingbot', 'ssh', 'nginx',
                   'postgresql', 'mariadb', 'mysql')

MUTATING_VERBS = ('start', 'stop', 'restart', 'reload', 'try-restart',
                  'reload-or-restart', 'kill', 'disable', 'mask')
READ_ONLY_VERBS = ('is-active', 'is-enabled', 'is-failed', 'show', 'status',
                   'list-units', 'list-unit-files', 'cat')


class ServiceGuardError(RuntimeError):
    """A mutating service action was refused."""


def normalise(unit):
    name = str(unit or '').strip()
    if not name:
        raise ServiceGuardError('empty unit name')
    if any(ch in name for ch in '*?[]'):
        raise ServiceGuardError(f'unit pattern refused: {name!r}')
    if name.endswith('.service'):
        name = name[:-len('.service')]
    return name


def guard(action, units):
    """Validate one mutating action. Raises ServiceGuardError when refused."""
    verb = str(action or '').strip()
    if verb not in MUTATING_VERBS:
        if verb in READ_ONLY_VERBS:
            return True
        raise ServiceGuardError(f'unknown systemctl action {verb!r}')
    if isinstance(units, str):
        units = [units]
    names = [normalise(u) for u in units or ()]
    if not names:
        raise ServiceGuardError(f'no unit given for {verb!r}')
    for name in names:
        if name in PROTECTED_UNITS:
            raise ServiceGuardError(
                f'{verb} {name} refused: protected service (owner approval is '
                f'required and it is outside every staging operation)')
        if name not in STAGING_UNITS:
            raise ServiceGuardError(
                f'{verb} {name} refused: not in the staging allow-list '
                f'{STAGING_UNITS}')
    return True


def guard_argv(argv):
    """Validate a full `systemctl <verb> <units...>` argv."""
    if not argv:
        raise ServiceGuardError('empty systemctl argv')
    verb = argv[0]
    units = []
    for arg in argv[1:]:
        if arg.startswith('-'):
            raise ServiceGuardError(f'systemctl option refused: {arg!r}')
        units.append(arg)
    return guard(verb, units)
