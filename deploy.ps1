param([string]$HostAlias="ubuntu@43.134.185.193")
Write-Host "Building Tailwind CSS locally..."
npm install
npm run build:css
Write-Host "Deploying files..."
$files = @(
    "core/exchange_handler.py", 
    "core/supply_demand.py",
    "core/user_runtime.py", 
    "core/supply_demand_v2.py",
    "core/supply_demand_pro.py",
    "main.py", 
    "database/db_handler.py",
    "database/models.py",
    "check_live_trades.py",
    "dashboard/app.py", "dashboard/static/manifest.json", 
    "dashboard/static/style-tw.css",
    "dashboard/static/script.js",
    "dashboard/templates/base.html",
    "dashboard/templates/_sidebar.html",
    "dashboard/templates/_nav.html",
    "dashboard/templates/index_mobile.html",
    "dashboard/templates/index_desktop.html",
    "dashboard/templates/login.html",
    "dashboard/templates/mybot.html",
    "dashboard/templates/reports.html",
    "dashboard/templates/billing.html",
    "dashboard/templates/settings.html",
    "dashboard/templates/_account_panels.html",
    "dashboard/templates/admin.html",
    "dashboard/templates/welcome.html",
    "dashboard/templates/admin_terminal.html",
    "dashboard/templates/lab.html",
    "dashboard/templates/reset_password.html"
)
foreach ($file in $files) { 
    scp $file "${HostAlias}:/home/ubuntu/trading-bot/${file}" 
}
Write-Host "Deploying brand assets..."
scp -r dashboard/static/brand "${HostAlias}:/home/ubuntu/trading-bot/dashboard/static/"
scp -r dashboard/static/icons "${HostAlias}:/home/ubuntu/trading-bot/dashboard/static/"
scp -r dashboard/static/social "${HostAlias}:/home/ubuntu/trading-bot/dashboard/static/"
scp -r site "${HostAlias}:/home/ubuntu/trading-bot/"
Write-Host "Restarting services..."
ssh $HostAlias "sudo systemctl restart tradingbot signaldeck-web"
Write-Host "Done!"
