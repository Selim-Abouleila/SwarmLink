from setuptools import find_packages, setup

package_name = "swarmlink_sim"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["tests"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", ["launch/swarm.launch.py"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    entry_points={"console_scripts": [
        "swarm_node = swarmlink_sim.swarm_node:main",
        "radio_node = swarmlink_sim.radio_node:main",
        "fault = swarmlink_sim.fault_cli:main",
        "mode = swarmlink_sim.mode_cli:main",
    ]},
)
