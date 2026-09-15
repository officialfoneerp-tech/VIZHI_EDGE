import os, re

def refactor_file(filepath):
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()

    # Find the nav inclusion to extract active and controls
    match = re.search(r'{% with active=\'([^\']+)\'(?:,\s*controls=(True|False))? %}{% include \'_nav.html\' %}{% endwith %}', content)
    if not match:
        print(f"Skipping {filepath}, no matching nav found.")
        return

    active_page = match.group(1)
    controls = match.group(2) if match.group(2) else 'False'

    extra_head = ""
    if "chart.umd.min.js" in content and "index.html" in filepath:
        extra_head = '<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>'
    
    # Extract ticker wrap if present
    before_shell = ""
    ticker_match = re.search(r'<!-- Live Ticker Tape -->[\s\S]*?<div class="ticker" id="tickerTape"></div>\s*</div>', content)
    if ticker_match:
        before_shell = ticker_match.group(0)

    header = f"{{% extends 'base.html' %}}\n{{% set active_page = '{active_page}' %}}\n{{% set show_controls = {controls} %}}\n\n"
    if extra_head:
        header += f"{{% block extra_head %}}\n  {extra_head}\n{{% endblock %}}\n\n"
    if before_shell:
        header += f"{{% block before_shell %}}\n  {before_shell}\n{{% endblock %}}\n\n"
    
    header += "{% block content %}"
    
    nav_str = match.group(0)
    _, rest = content.split(nav_str, 1)

    rest = re.sub(r'</body>\s*</html>', '{% endblock %}', rest)
    
    new_content = header + rest
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(new_content)
    print(f"Refactored {filepath}")

for filename in ['index.html', 'mybot.html', 'reports.html', 'settings.html', 'billing.html', 'admin.html', 'lab.html', 'welcome.html']:
    refactor_file(os.path.join('dashboard', 'templates', filename))

