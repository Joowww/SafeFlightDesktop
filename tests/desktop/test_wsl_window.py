from safeflight.app import use_x11_on_wsl


def test_the_window_uses_x11_only_on_wsl():
    wsl, linux, chosen = {}, {}, {"GDK_BACKEND": "wayland"}
    use_x11_on_wsl(wsl, "6.18.33.2-microsoft-standard-WSL2")
    use_x11_on_wsl(linux, "6.8.0-45-generic")
    use_x11_on_wsl(chosen, "6.18.33.2-microsoft-standard-WSL2")
    assert wsl == {"GDK_BACKEND": "x11"}
    assert linux == {}
    assert chosen == {"GDK_BACKEND": "wayland"}
