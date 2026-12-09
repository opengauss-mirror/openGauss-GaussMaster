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
import json
import logging
import time

from GaussMaster import global_vars
from GaussMaster.common.configs.kb_config import OPS_KB_TABLE_CONFIG
from GaussMaster.common.metadatabase.utils import get_vector_db
from GaussMaster.common.utils.base import timer_decorator
from GaussMaster.global_vars import LANGUAGE
from GaussMaster.llms.executor import llm_call, call_tool
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.config.dbmind_config import DBMIND_DETECTIONS
from GaussMaster.multiagents.agent_core.prompts.dba_prompt import EXTRACT_PROMPT, ALERT_MATCHING_PROMPT
from GaussMaster.multiagents.agent_core.utils.output_parse_util import output_parser
from GaussMaster.server.web.context_manager import current_user
from GaussMaster.utils.ui_output_util import formatter_title


class Schedule:
    """
    Instantiate the knowledge base fixed choreography step
    """

    def __init__(self, alarm, question, user_id, llm):
        self.alarm = alarm
        self.question = question
        self.user_id = user_id
        self.llm = llm

    async def run_as_scheduled(self):
        """Orchestration of diagnostic steps"""
        _, pipeline_tool = await self.get_procedure_from_vector_db()
        procedures_and_params = await self.extract_params(pipeline_tool)
        output = await self.execute_procedures(pipeline_tool, procedures_and_params)
        return output

    async def extract_params(self, pipeline_tool: dict):
        """Extract all parameters needed for diagnosis"""
        procedures_and_params = dict()
        step_queue = asyncio.Queue()
        await step_queue.put(pipeline_tool)
        while not step_queue.empty():
            current_tool = await step_queue.get()
            tool_name = current_tool["name"]
            tool = global_vars.tools_registry.get(tool_name)
            tool_params = {param_dict["name"]: param_dict["description"]
                           for param_dict in tool.__param_dict_list__}
            if self.alarm:
                params_dict = dict()
                for param in tool_params:
                    if param not in self.alarm:
                        raise ValueError(f"Incorrect value for parameter query, field {param} is missing")
                    if isinstance(self.alarm[param], str):
                        params_dict[param] = self.alarm[param].strip()
                    else:
                        params_dict[param] = self.alarm[param]
                
                procedures_and_params[tool_name] = params_dict

            else:  # 获取缺失的参数
                parsed_params = await self.extract_params_with_llm(tool_params)
                if tool_params.keys() - parsed_params.keys():
                    lines = []
                    for k in tool_params.keys() - parsed_params.keys():
                        lines.append(f"{k}:{tool_params[k]}")
                    params_str = '\n'.join(lines)
                    raise ValueError(f"如下参数解析失败:\n{params_str}\n请在问题中一次性给定所需参数。")

                procedures_and_params[tool_name] = parsed_params

            if isinstance(current_tool.get("yes"), dict):
                await step_queue.put(current_tool.get("yes"))

            if isinstance(current_tool.get("no"), dict):
                await step_queue.put(current_tool.get("no"))

            if isinstance(current_tool.get("anyway"), dict):
                await step_queue.put(current_tool.get("anyway"))

        return procedures_and_params

    @staticmethod
    async def execute_procedures(pipeline_tool, procedures_and_params):
        """Perform diagnostic steps"""
        diagnosis_process = []
        step_queue = asyncio.Queue()
        await step_queue.put(pipeline_tool)
        index = 1
        while not step_queue.empty():
            current_tool = await step_queue.get()
            tool_name = current_tool["name"]
            tool_params = procedures_and_params[tool_name]
            # 执行tool
            tool = global_vars.tools_registry.get(tool_name)
            logging.info(f"dispatcher ready to call tool={tool_name},params={tool_params}")
            try:
                results = await call_tool(tool_name, tool_params)
            except Exception as e:
                logging.error(f"tool={tool_name} execution error: {e}")
                raise e
            flag, result = results[0], results[1]
            logging.debug(f"tool=%s execution results: %s", tool_name, result)
            diagnosis_process.append(
                formatter_title(content=f'任务{index}. {tool.__description__}', level=3))
            index += 1
            for process in result:
                if not isinstance(process, dict):
                    continue

                diagnosis_process.append(process)
            if current_tool.get("anyway") is not None:
                await step_queue.put(current_tool.get("anyway"))
            elif flag and current_tool.get("yes"):
                await step_queue.put(current_tool.get("yes"))
            elif not flag and current_tool.get("no"):
                await step_queue.put(current_tool.get("no"))

        return diagnosis_process

    @timer_decorator
    async def get_procedure_from_vector_db(self) -> (str, dict):
        """检索运维知识库匹配对应故障场景运维步骤"""
        op_kb = get_vector_db(vector_config=OPS_KB_TABLE_CONFIG.get("CASE_OP"))
        case = await op_kb.search_vector(
            self.question, 1,
            distance=global_vars.configs.get('VECTOR', 'l2_distance_threshold')
        )
        if case:
            procedure = case[0][op_kb.cols.index('procedure_name') + 1]
            pipeline_tools = case[0][op_kb.cols.index('steps') + 1]
            pipeline_tools = json.loads(pipeline_tools)
            return procedure, pipeline_tools

        # 开放问题需再次检索
        prompt = ALERT_MATCHING_PROMPT.get(LANGUAGE, ALERT_MATCHING_PROMPT["en"]).format(
            inspection='\n'.join([v['anomaly_name'] for k, v in DBMIND_DETECTIONS.items()]),
            question=self.question
        )
        output = await llm_call(prompt, self.llm)
        case = await op_kb.search_vector(
            output, 1,
            distance=global_vars.configs.get('VECTOR', 'l2_distance_threshold')
        )
        if not case:
            raise ValueError('该诊断问题暂不支持')

        procedure = case[0][op_kb.cols.index('procedure_name') + 1]
        pipeline_tools = json.loads(case[0][op_kb.cols.index('steps') + 1])

        if not procedure:
            raise ValueError('该诊断问题暂不支持')

        return procedure, pipeline_tools

    async def extract_params_with_llm(self, params) -> dict:
        params_str = '\n'.join(f"{k}:{v}" for k, v in params.items() if v)
        prompt = EXTRACT_PROMPT.get("zh", EXTRACT_PROMPT["en"])
        now_time = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        prompt = prompt.format(params=params_str, question=self.question, time=now_time)
        res = await llm_call(prompt, self.llm)
        parsed_params, _ = output_parser.parse_params(res)
        return parsed_params


class Scheduled(Action):
    name: str = "Scheduled"
    echo_back: str = "调度中..."
    mark: str = "DISPATCHER_SCHEDULED"

    async def run(self, role):
        alarm = json.loads(role.goal)
        schedule = Schedule(alarm, role.anomaly_name, current_user.get(), self.llm)
        # 执行已编排步骤，流式输出诊断进度
        diag_process = await schedule.run_as_scheduled()
        role.diag_process = diag_process
        msg = CollaborateMessage(
            content=[role.goal, json.dumps(diag_process, ensure_ascii=False)],
            role=role.get_setting(),
            send_from=role.name,
            cause_by=self.name,
            send_to={'reporter'}
        )
        return msg