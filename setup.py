from pathlib import Path

from setuptools import setup

setup(
    name="keibascraper",
    version="4.0.0",
    author="new-village",
    url="https://github.com/new-village/KeibaScraper",
    description="A typed Python scraper for JRA race and horse data",
    long_description=Path("README.md").read_text(encoding="utf-8"),
    long_description_content_type="text/markdown",
    python_requires=">=3.10",
    install_requires=["requests>=2.28", "beautifulsoup4>=4.13"],
    packages=["keibascraper"],
    package_data={"keibascraper": ["py.typed"]},
)
