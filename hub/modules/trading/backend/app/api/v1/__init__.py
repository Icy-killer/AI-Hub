"""
API v1 路由包

★ v3.6.0 补上这个文件（之前缺失）：
   本地开发时 Python 3.3+ 的「命名空间包」机制让 `from app.api.v1 import xxx`
   照样能工作，所以本地测不出来；
   但 **PyInstaller 收集模块时需要真正的包**（有 __init__.py），
   缺了它 → 新增的路由模块不会进包 →
   表现为「本地正常，APP 里接口 404 Not Found」。

   踩过：新增 screener 模块后 APP 里评分榜接口直接 404。
"""
