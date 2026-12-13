from pathlib import Path

from setuptools import setup

VERSION = "4.0.2"
REPO = "https://github.com/new-village/KeibaScraper"
README = Path("README.md").read_text(encoding="utf-8")

setup(
    name="keibascraper",
    version=VERSION,
    author="new-village",
    url=REPO,
    description="A typed Python scraper for JRA race and horse data",
    long_description=README.replace("](./", f"]({REPO}/blob/v{VERSION}/"),
    long_description_content_type="text/markdown",
    python_requires=">=3.10",
    install_requires=["requests>=2.28", "beautifulsoup4>=4.13"],
    packages=["keibascraper"],
    package_data={"keibascraper": ["py.typed"]},
)
