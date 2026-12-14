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

import asyncio
from typing import Type, Union

from GaussMaster import global_vars
from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.base.team import Team


async def consume_queue(queue):
    """Consume results from queue until DONE signal is received."""
    while True:
        result = await queue.get()
        if isinstance(result, (list, tuple)) and result:
            first = result[0]
            if isinstance(first, dict) and first.get("name") == "DONE":
                yield result
                break
        yield result


class MultiAgents:

    def __init__(self, agent_manager):
        self.agent_manager = agent_manager

    async def agent_chat(self, **kwargs):
        # transfer model_name to llm
        kwargs["llm"] = kwargs.pop("model_name")
        # get native agent instance
        agent_name = kwargs.pop("agent_name")
        if agent_name not in self.agent_manager:
            raise ValueError("Incorrect value for parameter agent_name.")
        agent_cls: Union[Type[BaseAgent], Type[Team]] = self.agent_manager[agent_name]
        agent_inst = agent_cls(**kwargs)
        asyncio.create_task(agent_inst.run(with_message=kwargs["query"]))
        async for item in consume_queue(agent_inst.back_queue):
            yield item

    def agent_chat_terminate(self):
        pass

    def get_conversation_massage(self):
        pass


multi_agents = MultiAgents(global_vars.agent_manager)