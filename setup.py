from setuptools import setup, find_packages

setup(
    name="ss-tunnel",
    version="1.0.0",
    description="Advanced secure tunneling software - expose local services to the internet",
    author="SS-Tunnel",
    packages=find_packages(),
    python_requires=">=3.10",
    install_requires=[
        "aiohttp>=3.9.0",
        "websockets>=12.0",
        "pyyaml>=6.0",
        "cryptography>=41.0",
        "click>=8.1",
        "rich>=13.0",
        "colorama>=0.4.6",
        "aiofiles>=23.0",
        "jinja2>=3.1",
    ],
    entry_points={
        "console_scripts": [
            "ss-server=tunnel.server.main:cli",
            "ss-client=tunnel.client.main:cli",
        ],
    },
)
