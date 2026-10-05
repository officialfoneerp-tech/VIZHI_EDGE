import subprocess
pid = subprocess.check_output("pgrep -f 'python main.py' | head -n 1", shell=True).decode().strip()
out = subprocess.check_output(f"sudo ls -l /proc/{pid}/fd | grep '\\.db'", shell=True).decode()
print(out)
