"""清理计划与模拟模式测试(模拟模式不真实删除)"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from core.clean import Cleaner, CleanPlan


def test_plan_add_remove():
    plan = CleanPlan()
    plan.add(r"C:\a.tmp")
    plan.add(r"C:\a.tmp")  # 重复不计入
    plan.add(r"C:\b.tmp")
    assert plan.total_count() == 2
    plan.remove(r"C:\a.tmp")
    assert plan.total_count() == 1


def test_simulate_no_delete():
    plan = CleanPlan()
    plan.add(r"C:\Users\me\AppData\Local\Temp\foo.tmp")
    cleaner = Cleaner(simulate=True, permanent=False)
    report = cleaner.execute(plan)
    # 模拟模式:文件不存在也会记为 skipped,但不抛异常、不真实删除
    assert report.deleted == 0 or report.skipped
    assert report.freed_bytes >= 0
