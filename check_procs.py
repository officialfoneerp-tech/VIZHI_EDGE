import subprocess
out = subprocess.check_output("pgrep -af 'python'", shell=True).decode()
print(out)
