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
from datetime import datetime, timedelta

from GaussMaster import global_vars
from GaussMaster.common.utils.base import adjust_timezone
from GaussMaster.llms import instantiate_llm
from GaussMaster.llms.executor import call_tool
from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.tools.handler.handlers.preproc_handler import PreprocHandler
from GaussMaster.multiagents.agent_core.tools.handler.tool_env import ToolEnvironment
from GaussMaster.multiagents.agent_core.utils.exception_helper import stream_exception_catcher
from GaussMaster.utils.ui_output_util import DONE_FLAG


class ToolCaller(BaseAgent):
    name: str = "ToolCaller"
    question: str = None
    user_id: str
    session_id: str
    history_len: int = 1

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    @stream_exception_catcher
    async def run(self, with_message=None):
        if with_message:
            self.question = with_message
        async for step_output in self.interact_with_tool():
            await self.back_queue.put(step_output)
        await self.back_queue.put([DONE_FLAG])

    async def interact_with_tool(self):
        env = ToolEnvironment(user_id=self.user_id, session_id=self.session_id, question=self.question, history_len=self.history_len)
        env.llm = instantiate_llm(self.llm)
        if self.question == '当前有哪些告警':
            tz = adjust_timezone(global_vars.configs.get('TIMEZONE', 'tz'))
            end_time = datetime.now(tz)
            # 默认收集最近一小时内的告警
            start_time = end_time - timedelta(minutes=60)
            res = await call_tool('summary_alarms', params={
                'start_time': start_time.strftime('%Y-%m-%d %H:%M:%S'),
                'end_time': end_time.strftime('%Y-%m-%d %H:%M:%S')
            })
            yield res
        else:
            current_handler = PreprocHandler()
            while current_handler:
                async for step_output in current_handler.invoke(env):
                    yield step_output
                current_handler = current_handler.get_next_handler()