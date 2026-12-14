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
from typing import List

from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage


class NotifySummarize(Action):
    """Notify Summarize"""
    name: str = "NotifySummarize"

    async def run(self, messages: List[CollaborateMessage], **kwargs) -> CollaborateMessage:
        """Identify all experts recruited and notify summarize"""
        roles = kwargs.get("roles")
        send_to = {name for name in roles.keys() if name not in ("DBA", "reporter")}

        msg = CollaborateMessage(
            content=["AgentSummarize"],
            send_from='reporter',
            role=self.name,
            cause_by=NotifySummarize.get_class_name(),
            send_to=send_to
        )
        return msg