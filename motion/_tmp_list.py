import json, collections
inv = json.load(open('catalog/inventory.json', encoding='utf-8'))
items = inv['items']
print('total', len(items))
for it in items:
    if it['skill'] in ('card-theater','stacked-data-cards','ppt-animation','flowchart'):
        print(it['skill'], '|', it['entry'], '| index=', it.get('has_index_html'), '| meta=', it.get('has_meta'))
