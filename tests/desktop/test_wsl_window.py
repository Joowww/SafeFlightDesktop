from safeflight.ui.live_video import hardware_acceleration


def test_the_video_uses_the_graphics_card_except_on_wsl():
    assert not hardware_acceleration("6.18.33.2-microsoft-standard-WSL2")
    assert hardware_acceleration("6.8.0-45-generic")
    assert hardware_acceleration("11")
