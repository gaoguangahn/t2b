import time

from exfw.aw.device import Direction
from exfw.models.dynamic import DynamicCase


class TestIqiyiDynamic(DynamicCase):
    def test_drama_and_short_videos(self):
        self.step("启动爱奇艺")
        with self.tracer.collect(self.device.serial, "AppLaunch1", description="启动爱奇艺"):
            self.device.start_app(app_name="爱奇艺")
            time.sleep(5)
        update_cancel = self.device.find_element(resourceId="com.qiyi.video:id/cancel_btn", timeout=1)
        if update_cancel is not None:
            self.device.click(obj=update_cancel)
            time.sleep(2)

        self.step("浏览电视剧频道")
        self.device.click(text="电视剧")
        time.sleep(2)
        with self.tracer.collect(self.device.serial, "AppSwipe1", description="浏览电视剧频道"):
            self.device.swipe(direction=Direction.UP, times=3, interval=3)
            time.sleep(2)

        self.step("搜索小舍得")
        with self.tracer.collect(self.device.serial, "AppClick1", description="进入搜索"):
            self.device.click(point=(0.442, 0.073))
            time.sleep(2)
        self.device.click(point=(0.215, 0.080))
        time.sleep(2)
        self.device.set_text("小舍得")
        time.sleep(2)
        self.device.click(resourceId="com.qiyi.video:id/btn_search")
        time.sleep(2)

        self.step("播放小舍得")
        self.device.click(point=(0.298, 0.436))
        time.sleep(2)
        assert self.page_waiter.wait_activity(
            activity="org.iqiyi.video.activity.PlayerActivity", timeout=8
        ), "未进入小舍得播放页，探索时此入口跳转到 VIP 收银台"
        time.sleep(10)
        self.device.back()
        time.sleep(2)

        self.step("浏览短视频搜索结果")
        self.device.click(text="短视频")
        time.sleep(2)
        with self.tracer.collect(self.device.serial, "AppSwipe2", description="浏览短视频"):
            self.device.swipe(direction=Direction.UP, times=3, interval=2)
            time.sleep(2)

        self.step("返回爱奇艺首页")
        self.device.click(resourceId="com.qiyi.video:id/icon_back")
        time.sleep(2)
        self.device.click(resourceId="com.qiyi.video:id/icon_back")
        time.sleep(2)

        self.step("返回系统桌面")
        with self.tracer.collect(self.device.serial, "AppExit1", description="返回系统桌面"):
            self.device.home()
            time.sleep(2)
        assert self.page_waiter.wait_activity(
            activity="com.hihonor.android.launcher.unihome.UniHomeLauncher", timeout=3
        ), "未回到系统桌面"
