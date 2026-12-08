"""文档美化 · 端到端验收脚本（Playwright）。

跑法： .venv/bin/python hub/scripts/_db_e2e.py
"""
import sys, os, json, time, subprocess, urllib.request
sys.path.insert(0, '/Users/jiahu/AI-Hub')
from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:8924/'
TMP = '/tmp/db_e2e'
os.makedirs(TMP, exist_ok=True)

# 造一个测试源文件（markdown）
SRC = os.path.join(TMP, '季度复盘.md')
open(SRC, 'w', encoding='utf-8').write("""# 2026 年第三季度复盘

## 一、目标完成情况
本季度营收 1.28 亿元，同比增长 18%，完成年度目标的 72%。
毛利率提升至 41.2%，较上季度提高 2.1 个百分点。

## 二、关键指标
- 活跃用户 84.2 万，环比新增 11.3 万
- 付费转化率 6.8%，环比提升 0.9 个百分点
- 客户流失率 2.1%，控制在目标线以内

## 三、风险与挑战
主要风险集中在供应链交期不稳定与原材料价格波动两个方向。
部分区域的库存周转天数高于目标水平，需要在四季度重点处理。

## 四、下季度计划
四季度将围绕降本增效与新渠道拓展两条主线推进工作。
同时建立跨部门的协同机制，确保关键节点按期交付。

## 五、协作需求
需要财务与供应链团队在十月中旬前完成口径对齐。
""")

JS_ERR = []
results = []

def log(*a):
    print(*a, flush=True)

with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True,
                           executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    p = b.new_page(viewport={'width':1512, 'height':945})
    p.on('console', lambda m: JS_ERR.append(m.type + ': ' + m.text) if m.type == 'error' else None)
    p.on('pageerror', lambda e: JS_ERR.append('PAGEERROR: ' + str(e)))
    p.goto(BASE, wait_until='domcontentloaded', timeout=25000)
    p.wait_for_timeout(2500)

    log('THEME =', p.evaluate("document.documentElement.getAttribute('data-theme')"))
    log('流程步骤数 =', p.eval_on_selector_all('.db-flowstep', 'e=>e.length'))
    log('生成设置卡 =', p.eval_on_selector_all('.db-flowcard', 'e=>e.length'),
        '| 长度分段器 =', p.eval_on_selector_all('[data-seg="length"]', 'e=>e.length'))

    # ---- 上传 ----
    p.set_input_files('#fileInput', SRC)
    p.wait_for_timeout(400)
    p.click('#btnUpload')
    p.wait_for_selector('#btnGenerate', timeout=40000)
    p.wait_for_timeout(800)
    log('上传后 taskId 可见 =', p.evaluate("!!S.taskId"))
    log('上传后流程状态 =', p.eval_on_selector_all('.db-fstate', 'e=>e.map(x=>x.textContent.trim())'))

    # ---- 生成：6 页 ----
    def gen(page_label, length_key):
        p.click(f'[data-len="{length_key}"]')
        p.wait_for_timeout(200)
        log(f'  选中长度 {length_label} → on 标记 =',
            p.eval_on_selector_all('[data-len]', f'els=>els.filter(e=>e.classList.contains("on")).map(e=>e.dataset.len)'))
        p.click('#btnGenerate')
        # 等生成完成（结果页出现下载按钮）
        p.wait_for_selector('#btnToInspect', timeout=300000)
        p.wait_for_timeout(600)
        info = p.evaluate("""() => ({
            pc: S.result.page_count,
            fmt: S.result.out_format,
            url: S.result.download_url,
            name: S.result.out_name,
            size: S.result.out_size,
            settings: S.result.settings,
            dur: S.result.duration_ms,
        })""")
        # 下载
        dest = os.path.join(TMP, os.path.basename(info['name']))
        if os.path.exists(dest):
            os.remove(dest)
        r = p.request.get(BASE.rstrip('/') + info['url'])
        open(dest, 'wb').write(r.body())
        log(f'  [{page_label}] page_count={info["pc"]} out={info["name"]} '
            f'size={info["size"]} dur={info["dur"]}ms')
        log(f'  settings = {json.dumps(info["settings"], ensure_ascii=False)[:220]}')
        log(f'  下载 → {dest}')
        return info, dest

    info6, f6 = gen('6 页', 'p6')
    # 回准备页再生成 15 页
    p.click('.db-nav .nav-i[data-view="upload"]')
    p.wait_for_timeout(600)
    info15, f15 = gen('15 页', 'p15')

    # ---- 检验文件类型 ----
    for f in (f6, f15):
        t = subprocess.run(['file', f], capture_output=True, text=True).stdout.strip()
        log('  file:', t)

    results = {'p6': info6, 'p15': info15}

    # ---- JS 错误 ----
    real_err = [e for e in JS_ERR if 'favicon' not in e.lower()]
    log('JS ERRORS (excl favicon):', real_err)

    b.close()

print('\n===== SUMMARY =====')
print('6 页  →', results['p6']['pc'], 'pages,', results['p6']['name'])
print('15 页 →', results['p15']['pc'], 'pages,', results['p15']['name'])
print('页数随设置变化 =', results['p6']['pc'] != results['p15']['pc'])
