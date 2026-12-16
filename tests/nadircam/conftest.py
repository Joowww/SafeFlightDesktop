from importlib.util import find_spec

# The terrain renderer is an optional group (pyproject.toml).
collect_ignore = [] if find_spec("rasterio") else ["test_camera_orientation.py"]
