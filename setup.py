from glob import glob
import os

from setuptools import find_packages, setup

package_name = 'ros2_chat'


def _glob_files(pattern: str) -> list[str]:
    return [path for path in glob(pattern) if os.path.isfile(path)]


def _tree_data_files(root: str) -> list[tuple[str, list[str]]]:
    entries: list[tuple[str, list[str]]] = []
    if not os.path.isdir(root):
        return entries

    excluded_dirs = {'node_modules', 'coverage', '.turbo', '.vitest'}
    excluded_suffixes = {'.tsbuildinfo'}

    for current_root, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in excluded_dirs]
        file_paths = [
            os.path.join(current_root, filename)
            for filename in filenames
            if not any(filename.endswith(suffix) for suffix in excluded_suffixes)
        ]
        if not file_paths:
            continue
        destination = os.path.join('share', package_name, os.path.relpath(current_root, '.'))
        entries.append((destination, file_paths))
    return entries


setup(
    name=package_name,
    version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/launch', _glob_files('launch/*.launch.py')),
        ('share/' + package_name + '/config', _glob_files('config/*')),
        ('share/' + package_name + '/scripts', _glob_files('scripts/*')),
    ]
    + _tree_data_files('sidecar'),
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='dev',
    maintainer_email='dev@todo.todo',
    description='ROS 2 Jazzy bridge for Chat SDK based chat adapters',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'chat_bridge_node = ros2_chat.chat_bridge_node:main',
        ],
    },
)
