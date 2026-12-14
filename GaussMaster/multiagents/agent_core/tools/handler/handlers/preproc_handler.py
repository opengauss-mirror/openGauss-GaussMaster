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

"""ProprocHandler"""
import json
import logging

from GaussMaster.common.metadatabase.dao.dao_interaction_memory import get_qa_history
from GaussMaster.multiagents.agent_core.tools.handler.base import AbstractHandler
from GaussMaster.multiagents.agent_core.tools.handler.handlers.param_inferring_handler import ParamInferringHandler
from GaussMaster.multiagents.agent_core.tools.handler.handlers.tool_select_handler import ToolSelectionHandler
from GaussMaster.multiagents.agent_core.tools.handler.tool_env import ToolEnvironment, ChainStrategy, FinishReason
from GaussMaster.utils.ui_output_util import formatter_progress


class PreprocHandler(AbstractHandler):
    """ProprocHandler"""

    async def invoke(self, env: ToolEnvironment):
        # 1. 查询历史记录，获取finish_reason, times, intention_tool
        env.history = await get_qa_history(env.user_id, env.session_id, env.history_len)
        yield [formatter_progress('意图识别中')]
        # 2. 如果是新会话，或正常结束或超次数，执行tool_select_handler
        if not env.history:
            env.times = 0
            self.set_next(ToolSelectionHandler())
        else:
            latest_qa = env.history[-1]
            if latest_qa.finish_reason == FinishReason.NeedParam.value:
                env.times = latest_qa.times if latest_qa.times else 0
                logging.info(f'times: {env.times}')
                env.target_tool = json.loads(latest_qa.intention_tool)
                env.strategy = ChainStrategy.InferenceParam
                env.function_call = json.loads(latest_qa.function_call)
                self.set_next(ParamInferringHandler())
            # 3. 如果缺少参数，执行param_inferring_handler
            elif latest_qa.finish_reason in [FinishReason.ToolCall.value, FinishReason.TooManyTimes.value,
                                             FinishReason.Unsupported.value]:
                env.times = 0
                self.set_next(ToolSelectionHandler())