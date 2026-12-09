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
import time
import uuid
from datetime import datetime

from pydantic import ConfigDict

from GaussMaster.global_vars import LANGUAGE
from GaussMaster.multiagents.agent_core.agents.actions.hand_over import HandOver
from GaussMaster.server.web.context_manager import current_user
from GaussMaster.common.metadatabase.dao.dao_diagnostic_report import insert_diagnostic_report
from GaussMaster.common.metadatabase.schema import DiagnosticReport
from GaussMaster.multiagents.agent_core.agents.actions.agent_summarize import AgentSummarize
from GaussMaster.multiagents.agent_core.agents.actions.diag_end import DiagEnd
from GaussMaster.multiagents.agent_core.agents.actions.init_alarm_desc import InitAlarmDesc
from GaussMaster.multiagents.agent_core.agents.actions.notify_summarize import NotifySummarize
from GaussMaster.multiagents.agent_core.agents.actions.recruit_agents import RecruitAgents
from GaussMaster.multiagents.agent_core.agents.actions.summary_root_cause import SummaryRootCause
from GaussMaster.multiagents.agent_core.agents.actions.user_requirement import UserRequirement
from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.config.dbmind_config import DBMIND_DETECTIONS, alarm_to_inspection_key
from GaussMaster.multiagents.agent_core.utils.utils import extract_prompt_context
from GaussMaster.utils.ui_output_util import formatter_str, formatter_progress, formatter_tabs, \
    formatter_button


class Reporter(BaseAgent):
    model_config = ConfigDict(extra="allow")

    name: str = "reporter"
    desc: str = "你是一个极有用的数据库故障报告分析助手"
    question: str = ''
    report: dict = {}
    summary: str = ''

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.alarm = json.loads(kwargs['query'])
        self.user_id = current_user.get()
        self.question = DBMIND_DETECTIONS.get(
                alarm_to_inspection_key(self.alarm)
            ).get('name') if LANGUAGE == 'zh' else self.alarm["metric_name"]

        self.goal = self.question
        self._action_router({UserRequirement: [InitAlarmDesc],
                             RecruitAgents: [],
                             DiagEnd: [NotifySummarize],
                             AgentSummarize: [SummaryRootCause]})
        self._set_react_mode(react_mode="by_order")

    async def save_report_to_metadatabase(self):
        """ Save report to metadatabase """
        report_id = uuid.uuid4().hex
        start_time_str = self.report.get("AlarmDate")
        # The LLM may hallucinate an invalid AlarmDate (e.g. '2999-xx-xx ...');
        # fall back to the real start_time carried by the alarm JSON.
        try:
            datetime.strptime(start_time_str, "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            logging.warning("Invalid AlarmDate %r from LLM, fallback to alarm start_time.", start_time_str)
            start_time_str = self.alarm.get("start_time")
        end_time_str = self.alarm.get("end_time", None)
        report_args = {
            'report_id': report_id,
            'user_id': self.user_id,
            'alarm_title': self.report.get("AlarmTitle"),
            'instance': self.alarm.get('instance'),
            'start_at': datetime.strptime(start_time_str, "%Y-%m-%d %H:%M:%S"),
            'description': self.report.get("AlarmDescription"),
            'root_cause': self.report.get("RootCause"),
            'solution_advice': self.report.get("SolutionAdvise"),
            'diagnosis': json.dumps(self.report.get("Diagnosis"), ensure_ascii=False),
            'cleared': bool(self.alarm.get('end_time')),
            'created_at': int(time.time() * 1000),
            'end_at': datetime.strptime(end_time_str, "%Y-%m-%d %H:%M:%S") if end_time_str else None
        }
        report = DiagnosticReport(**report_args)
        await insert_diagnostic_report(report)
        report_args.update({"start_at": start_time_str, "end_at": end_time_str})

        return report_args

    def update_diagnose_process(self, messages: list) -> CollaborateMessage:
        """Update the multi-expert diagnosis process in the report for front-end display"""
        diagnosis_report = []
        prompt_data = []
        if self.report.get("Diagnosis", {}):
            # multi-agent scene
            diagnosis_report = self.report["Diagnosis"]  # 初始诊断报告已包含DBA的诊断过程
            if isinstance(diagnosis_report, dict):
                prompt_data.append(f"{diagnosis_report.get('name')}规划如下:")
                prompt_data.append(f"{diagnosis_report.get('data')}")

        for msg in messages:
            # 只保留诊断专家报告
            if msg.cause_by != AgentSummarize.get_class_name():
                continue
            # 为每个消息增加对应专家名称
            if not msg.content:
                continue
            report = msg.content[-1]
            diagnosis_report.append({"name": msg.send_from, "data": report})

            # 记录每个专家的自总结信息用于reporter整体总结
            prompt_data.append(f"专家{msg.send_from}的诊断结论如下:")
            prompt_data.extend(report[:2])

        self.report["Diagnosis"] = formatter_tabs(diagnosis_report)

        # 过滤格式信息，提取内容，用于后续喂给reporter用于推理根因与解决方案
        content = []
        extract_prompt_context(prompt_data, content)
        content = "\n".join(content)
        msg = CollaborateMessage(
            content=[content],
            role=self._setting,
            send_from=self.name,
            send_to={self.name},
        )
        return msg

    async def set_final_report(self, message: CollaborateMessage):
        """Generate final report"""
        self.summary = message.content[0]
        self.report["RootCause"] = self.summary
        # 输出解决方案
        self.report["SolutionAdvise"] = message.content[-1]

        return await self.save_report_to_metadatabase()

    async def _expert_observe(self, news: list):
        """Subscribe to the reporter's observation messages"""
        if not news:
            return
        msg = news[-1]

        self.set_actions(self.action_router.get(msg.cause_by, {}))

        if msg.cause_by in [RecruitAgents.get_class_name(), HandOver.get_class_name()]:
            # 纵向第二阶段，保存多智能体协作下的DBA报告
            if msg.cause_by == RecruitAgents.get_class_name():
                # handover场景不属于多智能体场景，因此不记录DBA报告
                self.report["Diagnosis"] = [{"name": msg.send_from, "data": msg.content[0]}]

            # reporter可能同时接收到用户请求与DBA招募专家后的请求
            if news[0].cause_by == UserRequirement.get_class_name():
                self.set_actions([InitAlarmDesc])
        else:
            self.set_actions(self.action_router.get(msg.cause_by, {}))

    async def _act(self) -> CollaborateMessage:
        """Execute reporter action"""
        # 设置回显
        if self.ac.todo.echo_back:
            await self.back_queue.put([formatter_progress(self.ac.todo.echo_back, self.ac.todo.get_mark(self))])

        logging.info(f"{self.name}: to do {self.ac.todo}({self.ac.todo.goal})")
        if isinstance(self.ac.todo, SummaryRootCause):
            res = self.update_diagnose_process(self.ac.news)
            summary = []
            # 当只有一个专家时，专家的自总结直接作为最终总结
            if len(self.ac.news) == 1:
                summary = self.ac.news[0].content[-1]
            response = await self.ac.todo.run(res, goal=self.goal, summary=summary)
        else:
            response = await self.ac.todo.run(self.ac.history,
                                              report=self.report,
                                              roles=self.ac.env.roles)

        if isinstance(response, CollaborateMessage):
            msg = response
        else:
            raise TypeError(f"{self.ac.todo} output format exception")

        # 生成最后回显，诊断任务结束
        if isinstance(self.ac.todo, SummaryRootCause):
            report_content = await self.set_final_report(response)
            report = [formatter_str(self.summary),
                      formatter_button(name='诊断步骤', question=0, text=report_content)]
            await self.back_queue.put(report)

        return msg