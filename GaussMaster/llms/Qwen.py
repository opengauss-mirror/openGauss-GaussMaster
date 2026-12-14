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
from typing import Union

from GaussMaster.common.async_executor import run_in_thread_pool
from GaussMaster.llms import llm_registry
from GaussMaster.llms.base.BaseLLM import BaseLLM, call_text_post, call_stream_post
from GaussMaster.llms.llm_utils import check_message, LLMRole, LLMType, general_postprocess_output

req_header = {
    "Accept": "text/event-stream",
    "Cache-Control": "no-cache",
    "Content-type": "application/json"
}


@llm_registry(name='Qwen')
class Qwen(BaseLLM):
    """
    Qwen
    """
    temperature: float = 0.0
    url = ""
    headers = {'Content-Type': 'application/json; charset=utf-8', 'Accept-Charset': 'utf-8'}
    data = {}

    def __init__(self, model, url, temperature=0, stream=False):
        super().__init__(model, url, temperature, stream)
        self.data = {
            "model": model,
            "messages": None,
            "tools": None,
            "frequency_penalty": 0.5,
            "seed": None,
            "temperature": 0.01,
            "top_p": 1.0,
            "skip_special_tokens": True,
            "stream": stream,
        }

    @property
    def llm_type(self) -> str:
        return LLMType.QWEN

    @check_message
    async def invoke(self, prompt: Union[list, str]) -> tuple:
        """
        :return:
            result: str, llm plain response
            function_call: dict, {'name': 'xx', 'arguments':{}}
        """
        if isinstance(prompt, str):
            prompt = [{LLMRole.USER: prompt}]
        self.data['messages'] = prompt
        logging.debug('-----------------prompt-----------------')
        for item in prompt:
            logging.debug(item)
        logging.debug('+++++++++++++++++prompt+++++++++++++++++')
        st = time.time()
        total_token = 0
        if self.data['stream']:
            finish_message, _, ft, metrics, total_token = await run_in_thread_pool(call_stream_post,
                                                                                    self.url,
                                                                                    self.data, req_header,
                                                                                    "", st, total_token)
        else:
            finish_message, _, ft, metrics, total_token = await run_in_thread_pool(call_text_post,
                                                                                   self.url,
                                                                                   self.data, req_header)
        final_answer = finish_message if self.data['stream'] else finish_message["content"]
        final_answer, think = general_postprocess_output(final_answer)
        total_time = time.time() - st
        per_token_time = total_time / total_token
        logging.info(f"\nFinal Ans:\n{final_answer}")
        logging.info(
            f"\nFirst Token time: {ft}, Total token: {metrics['completion_tokens']}, "
            f"Per Token Time: {per_token_time}, Call Time: {total_time}")
        return final_answer, think

    async def invoke_with_tools(self, prompt: Union[list, str], tools: list = None) -> tuple:
        """invoke llm with tools"""
        if isinstance(prompt, str):
            prompt = [{LLMRole.USER: prompt}]
        self.data['messages'] = prompt
        self.data['tools'] = tools
        logging.debug('-----------------prompt-----------------')
        for item in prompt:
            logging.debug(item)
        logging.debug('tools: %s', tools)
        logging.debug('+++++++++++++++++prompt+++++++++++++++++')
        st = time.time()
        total_token = 0
        if self.data['stream']:
            raise ValueError('Stream is not supported in invoke_with_tools')
        finish_message, finish_reason, ft, metrics, total_token = await run_in_thread_pool(call_text_post,
                                                                                           self.url,
                                                                                           self.data, req_header)
        total_time = time.time() - st
        per_token_time = total_time / total_token
        func_call = {}
        plain_response = ''
        if finish_reason == 'tool_calls':
            func_call = {
                "arguments": json.loads(finish_message['tool_calls'][0]["function"]["arguments"]),
                "name": finish_message["tool_calls"][0]["function"]["name"]
            }
        else:
            plain_response = finish_message["content"]

        logging.info(f"Final Ans:\nplain_response: {plain_response}\nfunc_call: {func_call}")
        logging.info(
            f"First Token time: {ft}, Total token: {metrics['completion_tokens']}, "
            f"Per Token Time: {per_token_time}, Call Time: {total_time}")
        return plain_response, func_call