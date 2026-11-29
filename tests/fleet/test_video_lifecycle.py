from PIL import Image
from models.FleetVideo import FleetVideo
from test_fleet import pair,authorize,wait


def test_old_picture_is_removed_and_identical_frames_are_only_possible_freeze():
    clock=[0.]
    video=FleetVideo('drone_01','sim:test',clock=lambda:clock[0])
    assert video.snapshot()['stale'] and video.display_frame() is None
    video._publish(Image.new('RGB',(30,20),'red'))
    clock[0]=1
    assert video.display_frame() and not video.snapshot()['stale']
    clock[0]=3
    assert video.snapshot()['stale'] and video.display_frame() is None
    video._publish(Image.new('RGB',(30,20),'red'))
    clock[0]=6
    video._publish(Image.new('RGB',(30,20),'red'))
    assert video.snapshot()['frozen'] and not video.snapshot()['stale']
    video._publish(Image.new('RGB',(30,20),'blue'))
    assert not video.snapshot()['frozen']


def test_one_video_loss_does_not_revoke_mavlink_or_other_video(pair):
    fleet,_=pair
    authorize(fleet,'drone_01');authorize(fleet,'drone_02')
    videos=[FleetVideo(k,'sim:'+k,stale_s=.1).start() for k in fleet.vehicles]
    try:
        assert wait(lambda:all(v.frame_count>1 for v in videos))
        videos[1].paused.set()
        assert wait(lambda:videos[1].snapshot()['stale'])
        previous=videos[0].frame_count
        assert wait(lambda:videos[0].frame_count>previous)
        assert all(s.manager.guard.state=='AUTHORIZED' for s in fleet.vehicles.values())
        assert all(s.manager.snapshot().heartbeat_age_s<1 for s in fleet.vehicles.values())
    finally:
        for v in videos:v.close()
