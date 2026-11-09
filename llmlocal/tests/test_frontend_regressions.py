"""前端静态回归测试：守护 P10–P12 黑屏 / P13 空白两个已修复 bug 不复发。

不引入 Node 工具链，直接对 static/app.js 源码做结构断言：
1. v-model 表达式必须是合法赋值目标（修复前 v-model="!!detail" 导致 Vue 模板编译失败、整页黑屏）；
2. 模板中使用的所有大写组件标签必须出现在 app.component 注册表（修复前 P13 漏注册、主区空白）；
3. 深链白名单 ?_views 与侧边栏菜单 index 集合一致（?view= 深链功能配套约束）。
"""

from __future__ import annotations

import re
from pathlib import Path

APP_JS = Path(__file__).resolve().parent.parent / "static" / "app.js"


def _js() -> str:
    return APP_JS.read_text(encoding="utf-8")


def test_vmodel_expressions_are_assignable():
    """v-model 只能是成员表达式（P10 黑屏 bug：v-model="!!detail" 编译期崩掉整页）。"""
    js = _js()
    exprs = re.findall(r'v-model(?::[\w.-]+)?="([^"]+)"', js)
    assert exprs, "应至少存在一个 v-model 绑定"
    for expr in exprs:
        assert re.fullmatch(r"[A-Za-z_$][\w$]*(?:[.\[][\w$\]'\"]*)*", expr.strip()), (
            f"非法 v-model 表达式（不可赋值）: {expr!r}"
        )


def test_all_template_components_registered():
    """模板里用到的组件标签必须全部注册（P13 空白 bug：组件定义了但没进注册表）。"""
    js = _js()
    m = re.search(r"app\.component\(k,\s*v\).*?Object\.entries\(\{([^}]*)\}\)", js, re.S)
    assert m, "未找到 app.component 批量注册语句"
    registered = set(re.findall(r"\b(P\d{2}[A-Za-z]*|Console)\b", m.group(1)))
    # 模板里以 <Pxx / <Console 形式使用的组件标签
    used = set(re.findall(r"<(P\d{2}[A-Za-z]*|Console)\s", js))
    missing = used - registered
    assert not missing, f"组件未注册: {sorted(missing)}"


def test_deeplink_whitelist_matches_menu():
    """?view= 深链白名单与侧边栏菜单 index 一一对应。"""
    js = _js()
    wl = re.search(r"_views\s*=\s*new Set\(\[([^\]]*)\]\)", js)
    assert wl, "未找到 _views 深链白名单"
    whitelist = set(re.findall(r'"(\w+)"', wl.group(1)))
    menu = set(re.findall(r'el-menu-item\s+index="(\w+)"', js))
    assert menu, "未找到侧边栏菜单项"
    assert whitelist == menu, f"白名单与菜单不一致: 仅白名单 {sorted(whitelist - menu)}, 仅菜单 {sorted(menu - whitelist)}"
