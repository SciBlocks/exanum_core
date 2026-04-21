from docker_ctrl.config import RunnerSettings


def test_defaults() -> None:
    s = RunnerSettings()
    assert s.port == 9001
    assert s.container_image.startswith("bigdft-platform-user")
    assert s.container_cpus > 0
