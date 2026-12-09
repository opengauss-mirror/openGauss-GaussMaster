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
import json
import logging
from datetime import datetime
from typing import List

from GaussMaster import global_vars
from GaussMaster.common.utils.base import adjust_timezone
from GaussMaster.global_vars import LANGUAGE
from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.agents.actions.user_requirement import UserRequirement
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.config.dbmind_config import DBMIND_DETECTIONS, alarm_to_inspection_key
from GaussMaster.multiagents.agent_core.prompts.reporter_prompt import alarm_desc_prompt
from GaussMaster.multiagents.agent_core.utils.output_parse_util import CustomOutputParser


class InitAlarmDesc(Action):
    name: str = "InitAlarmDesc"
    echo_back: str = "reporter初始化告警中..."
    mark: str = "INIT_ALARM"

    async def run(self, messages: List[CollaborateMessage], **kwargs) -> CollaborateMessage:
        """Format alert"""
        # Reporter may receive user requests and DBA's request to recruit experts at the same time
        question = ""
        for msg in messages:
            if msg.cause_by == UserRequirement.get_class_name():
                question = msg.content[0]

        report = kwargs.get("report")
        tz = adjust_timezone(global_vars.configs.get('TIMEZONE', 'tz'))
        now_time = datetime.now(tz).strftime('%Y-%m-%d %H:%M:%S')
        prompt = alarm_desc_prompt.get(LANGUAGE).format(alarm_info=question, time=now_time)
        output = await llm_call(prompt, self.llm, f"time: {now_time}")

        output = CustomOutputParser.parse_json(output)
        output = output.return_values

        def set_alarm_info(alarm):
            logging.debug(f"Incorrect output format of the model: %s", output)
            alarm = json.loads(alarm)
            report["AlarmTitle"] = DBMIND_DETECTIONS.get(
                alarm_to_inspection_key(alarm)
            ).get('name') if LANGUAGE == 'zh' else alarm["metric_name"]
            report["AlarmDate"] = alarm["start_time"]
            report["AlarmDescription"] = alarm["alarm_content"]

        if isinstance(output, dict):
            try:
                report["AlarmTitle"] = output["AlarmTitle"]
                report["AlarmDate"] = output["AlarmDate"]
                report["AlarmDescription"] = output["AlarmDescription"]
            except Exception:
                set_alarm_info(question)
        else:
            set_alarm_info(question)

        msg = CollaborateMessage(
            content=[report],
            role=self.name,
            send_from='reporter'
        )
        return msg