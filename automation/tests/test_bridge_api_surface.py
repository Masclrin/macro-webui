# -*- coding: utf-8 -*-
"""桥接 API 拆分不变式回归。

背景：`bridge/automation_api.py` 原为单个 2193 行、59 方法的巨型 Mixin，
已按职责拆分到 `bridge/api/` 子包（见 docs/规划/上帝文件拆分方案.md §2.4）。

本测试锁住三条不变式，防止后续改动把它"长回去"或引入 MRO 遮蔽：

1. `AutomationApiMixin` 是**纯组合**（自身不定义业务方法）；
2. 组成它的子 Mixin 全部在 MRO 中；
3. 任何方法名**只在一个** Mixin 里定义（无遮蔽 —— 项目历史上
   `params_api.py` 出过"方法被 MRO 遮蔽、前端调用静默失效"的事故）。

运行：`python -m automation.tests.test_bridge_api_surface`
"""
import inspect

from bridge.automation_api import AutomationApiMixin

# 构成组合的 7 个职责 Mixin（与 bridge/api/__init__.py 保持一致）
EXPECTED_MIXINS = [
    "EditorHotkeyApiMixin",
    "RunApiMixin",
    "PreviewApiMixin",
    "WindowApiMixin",
    "PickerApiMixin",
    "AssetsApiMixin",
    "CoordOverlayApiMixin",
]


def test_composition_is_pure():
    """AutomationApiMixin 自身不应再定义业务方法（只做组合）。"""
    own = [
        n for n, _ in inspect.getmembers(AutomationApiMixin, inspect.isfunction)
        if n in AutomationApiMixin.__dict__
    ]
    assert not own, f"AutomationApiMixin 又长回了自己的方法: {own}"
    print("  OK 纯组合，无自有业务方法")


def test_all_mixins_in_mro():
    mro = [c.__name__ for c in AutomationApiMixin.__mro__]
    missing = [m for m in EXPECTED_MIXINS if m not in mro]
    assert not missing, f"MRO 缺少 Mixin: {missing}\n实际 MRO: {mro}"
    print(f"  OK MRO 含全部 {len(EXPECTED_MIXINS)} 个子 Mixin")


def test_no_method_shadowing():
    """同一方法名不得出现在两个 Mixin 中（否则 MRO 会遮蔽）。"""
    owners: dict[str, list[str]] = {}
    for base in AutomationApiMixin.__mro__:
        if base is object or base is AutomationApiMixin:
            continue
        for name in base.__dict__:
            fn = getattr(base, name, None)
            if inspect.isfunction(fn):
                owners.setdefault(name, []).append(base.__name__)
    dupes = {n: v for n, v in owners.items() if len(v) > 1}
    assert not dupes, f"存在被遮蔽的方法: {dupes}"
    print(f"  OK {len(owners)} 个方法无重名遮蔽")


def test_api_surface_not_empty():
    """基本健全性：公开 API 数量在合理区间（防止搬运时漏掉整块）。"""
    public = [
        n for n in dir(AutomationApiMixin)
        if not n.startswith("_") and callable(getattr(AutomationApiMixin, n))
    ]
    assert len(public) >= 40, f"公开 API 数量异常偏少: {len(public)}"
    print(f"  OK 公开 API 数量 {len(public)}")


if __name__ == "__main__":
    failed = 0
    for fn in (test_composition_is_pure, test_all_mixins_in_mro,
               test_no_method_shadowing, test_api_surface_not_empty):
        try:
            print(f"[{fn.__name__}]")
            fn()
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL: {exc}")
    print("\n全部通过" if not failed else f"\n{failed} 项失败")
    raise SystemExit(1 if failed else 0)
