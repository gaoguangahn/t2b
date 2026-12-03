import time

from exfw.aw.device import Direction
from exfw.models.dynamic.base_case import DynamicCase


class TestBaiduMagic6(DynamicCase):
    watcher = [
        {
            "text": "添加到主屏幕",
            "action": {
                "type": "click",
                "target": {"resourceId": "android:id/button2"},
            },
        }
    ]

    def test_baidu_magic6(self):
        self.step("启动百度")
        with self.tracer.collect(self.device.serial, "AppLaunch1", description="启动百度"):
            self.device.start_app(app_name="百度")
            time.sleep(3)

        self.step("浏览百度首页")
        with self.tracer.collect(self.device.serial, "AppSwipe1", description="浏览百度首页"):
            self.device.swipe(direction=Direction.UP, times=5)
            time.sleep(2)
            self.device.swipe(direction=Direction.DOWN, times=3)
            time.sleep(2)

        self.step("搜索 Magic6")
        with self.tracer.collect(self.device.serial, "AppClick1", description="打开百度搜索框"):
            self.device.click(point=(0.362, 0.079))
            time.sleep(2)
        self.device.set_text("Magic6")
        time.sleep(2)
        with self.tracer.collect(self.device.serial, "AppClick2", description="提交 Magic6 搜索"):
            self.device.click(text="搜索")
            time.sleep(2)

        self.step("浏览搜索结果")
        with self.tracer.collect(self.device.serial, "AppSwipe2", description="浏览 Magic6 搜索结果"):
            self.device.swipe(direction=Direction.UP, times=5)
            time.sleep(2)
            self.device.swipe(direction=Direction.DOWN, times=3)
            time.sleep(2)

        self.step("返回百度首页")
        with self.tracer.collect(self.device.serial, "AppClick3", description="返回百度首页"):
            self.device.click(description="首页")
            time.sleep(2)
        self.popup_handler.handle(watcher=self.watcher)
        time.sleep(2)

        self.step("返回系统桌面")
        with self.tracer.collect(self.device.serial, "AppExit1", description="返回系统桌面"):
            self.device.home()
            time.sleep(2)
        assert self.page_waiter.wait_activity(
            activity="com.hihonor.android.launcher.unihome.UniHomeLauncher", timeout=3
        ), "用例结束后未回到系统桌面"
