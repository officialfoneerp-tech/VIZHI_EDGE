#!/usr/bin/env python3
import yaml

with open('/home/ubuntu/trading-bot/config.yaml', 'r') as f:
    config = yaml.safe_load(f)

config['dry_run'] = False

with open('/home/ubuntu/trading-bot/config.yaml', 'w') as f:
    yaml.dump(config, f, default_flow_style=False)

print("dry_run set to False in config.yaml")
