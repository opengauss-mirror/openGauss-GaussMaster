# Copyright (c) 2026 Huawei Technologies Co.,Ltd.
#
# openGauss is licensed under Mulan PSL v2.
# You can use this software according to the terms and conditions of the Mulan PSL v2.
# You may obtain a copy of Mulan PSL v2 at:
#
#          http://license.coscl.org.cn/MulanPSL2
#
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND,
# EITHER EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT,
# MERCHANTABILITY OR FIT FOR A PARTICULAR PURPOSE.
# See the Mulan PSL v2 for more details.

import importlib
import inspect
import logging
import pkgutil
import sys
from collections import defaultdict
from types import ModuleType
from typing import Dict, Type, Optional, Set, Union


from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.base.team import Team


MODULE_PATH = "GaussMaster.multiagents.agent_core.agents.agent_app"


def _import_module(module_path: str) -> Optional[ModuleType]:
    """Import the module from the specified module path"""
    if module_path in sys.modules:
        module = sys.modules[module_path]
    else:
        try:
            module = importlib.import_module(module_path)
        except (ImportError, ValueError) as e:
            logging.warning(f"Importing module {module_path} failed: {e}")
            return None

    return module


class AgentManager:
    """
    Advanced Agent manager, supports importing Agent classes via module path (a.b.c)
    Features:
    1. Support importing Agent class through dot-separated module path
    2. Multiple base classes can be set as filtering conditions
    3. Support recursive search of submodules
    4. Provide rich Agent management interface
    """
    def __init__(self, recursive: bool = True):
        """
        Initialize Agent Manager

        :param recursive: Whether to search submodules recursively
        """
        # Base class list, used to filter Agent classes that meet the requirements
        self.base_classes = [BaseAgent, Team]
        self.recursive = recursive
        self.agents: Dict[str, Union[Type[BaseAgent], Type[Team]]] = (
            defaultdict()
        )
        self._loaded_modules: Set[str] = set()  # 已加载的模块路径

    def load_from_module_path(self, module_path: str) -> int:
        """
        Imports the Agent class from the specified module path

        :param module_path: Dot-separated module paths (e.g. "a.b.c")
        :return: The number of agents loaded
        """
        try:
            # Try importing the main module
            main_module = _import_module(module_path)
            if main_module is None:
                return 0

            return self._load_from_module(main_module)
        except Exception as e:
            logging.warning(f"Failed to load module {module_path}: {e}")
            return 0

    def load_from_module_object(self, module: ModuleType) -> int:
        """
        Import the Agent class from the module object

        :param module: Loaded Python modules
        :return: The number of agents loaded
        """
        if module.__name__ in self._loaded_modules:
            return 0

        return self._load_from_module(module)

    def _load_from_module(self, module: ModuleType) -> int:
        """Loads the Agent class from a module and its submodules"""
        module_name = module.__name__

        # Check if the module is loaded
        if module_name in self._loaded_modules:
            return 0

        # Mark module as loaded
        self._loaded_modules.add(module_name)

        # Loads an Agent from the current module
        count = self._extract_agents_from_module(module)

        # Recursively load submodules
        if hasattr(module, '__path__'):
            for _, submod_name, _ in pkgutil.iter_modules(
                    path=module.__path__,
                    prefix=module.__name__ + '.'
            ):
                try:
                    submodule = _import_module(submod_name)
                    if submodule is None:
                        continue

                    count += self._load_from_module(submodule)
                except Exception as e:
                    logging.warning(f"Failed to load submodule {submod_name}: {e}")
        return count

    def _extract_agents_from_module(self, module: ModuleType) -> int:
        """Extract the Agent class from a single module"""
        count = 0

        for _, obj in inspect.getmembers(module):
            # Skipping non-class members
            if not inspect.isclass(obj):
                continue

            # Check if the Agent class
            if self._is_valid_agent(obj):
                if obj.__module__ == module.__name__:
                    # Registering the Agent Class
                    self.register_agent(obj)
                    count += 1

        return count

    def register_agent(self, cls: Union[Type[BaseAgent], Type[Team]]):
        """Register agent"""
        agent_name = cls.model_fields["name"].default
        if agent_name in self.agents:
            raise ValueError(f"{agent_name} already register!")
        self.agents[agent_name] = cls

    def _is_valid_agent(self, agent_cls: Type) -> bool:
        """Check if the class is a valid Agent"""
        if self.base_classes:
            for base_cls in self.base_classes:
                # Skipping the base class itself
                if agent_cls is base_cls:
                    continue

                # Check if it is a subclass of the base class
                if issubclass(agent_cls, base_cls):
                    return True
            return False

        # If no base class filter is set, all classes are accepted
        return True

    def get_agent(self, name: str) -> Type[Union[BaseAgent, Team]]:
        """Get the Agent class by path"""
        return self.agents.get(name)

    def get_all_agents(self) -> Dict[str,  Type[Union[BaseAgent, Team]]]:
        """Get all registered Agents"""
        return dict(self.agents)

    def agents_by_base_class(self, base_class: Type) -> Dict[str, Type]:
        """Get all Agents of the specified base class"""
        if base_class not in self.base_classes:
            return {}
        return {
            name: v for name, v in self.agents.items()
            if issubclass(v, base_class) and v is not base_class
        }

    def agent_count(self) -> int:
        """Returns the number of agents"""
        return len(self.agents)

    def is_loaded(self, name: str) -> bool:
        """Check if the Agent is loaded"""
        return name in self.agents

    def clear_all(self) -> None:
        """Clear all loaded Agents"""
        self.agents.clear()
        self._loaded_modules.clear()

    def __contains__(self, name: str) -> bool:
        return self.is_loaded(name)

    def __getitem__(self, name: str) -> Type:
        return self.get_agent(name)

    def __iter__(self):
        return iter(self.agents.keys())

    def __len__(self) -> int:
        return self.agent_count()

    def __repr__(self) -> str:
        base_classes = ", ".join(cls.__name__ for cls in self.base_classes) if self.base_classes else "无"
        return (f"<AgentManager(agents={len(self)}, "
                f"base_classes=[{base_classes}], "
                f"recursive={self.recursive})>")


def initialize_agents() -> AgentManager:
    agent_manager = AgentManager()
    agent_manager.load_from_module_path(MODULE_PATH)
    return agent_manager