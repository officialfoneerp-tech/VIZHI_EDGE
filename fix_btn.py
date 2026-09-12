import re

with open('./dashboard/templates/admin_vps.html', 'r', encoding='utf-8') as f:
    text = f.read()

replacement = '''        <div class="cfield">
          <label>&nbsp;</label>
          <button class="btn" style="width:100%;justify-content:center;height:35px;margin-top:1px;" onclick="makeCoupon()">Create coupon</button>
        </div>'''

text = re.sub(r'<div class="cfield" style="align-self:end;">.*?</div>', replacement, text, flags=re.DOTALL)

with open('./dashboard/templates/admin_vps.html', 'w', encoding='utf-8') as f:
    f.write(text)

