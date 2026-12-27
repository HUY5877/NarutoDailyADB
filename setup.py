"""Package shared images from their existing source directory without copying them."""

from setuptools import find_packages, setup


packages = find_packages(include=["naruto_daily*", "naruto_weekly*", "naruto_team_raid*"])
setup(packages=[*packages, "naruto_daily.assets"])
