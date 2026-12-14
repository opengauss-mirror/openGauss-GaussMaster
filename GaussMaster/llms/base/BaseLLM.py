# Copyright (c) 2025 Huawei Technologies Co., Ltd.
# openGauss-GaussMaster is licensed under Mulan PSL v2.
# You can use this software according to the terms and conditions of the Mulan PSL v2.
# You may obtain a copy of Mulan PSL v2 at:
#          http://license.coscl.org.cn/MulanPSL2
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND,
# EITHER EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT,
# MERCHANTABILITY OR FIT FOR A PARTICULAR PURPOSE.
# See the Mulan PSL v2 for more details.

""" LLM abstract class """
import functools
import json
import logging
import time
from abc import ABC, abstractmethod
from typing import Union

from GaussMaster.common.exceptions import LLMException, ModelServiceException, \
    ThirdPartyLLMException
from GaussMaster.common.http import create_requests_session
from GaussMaster.common.http.ssl import get_ssl_context
from GaussMaster.constants import COMMON_LLM_TIMEOUT, STREAM_LLM_TIMEOUT


class BaseLLM(ABC):
    """LLM abstract class"""

    def __init__(self, model, url, temperature, stream):
        self.name = model
        self.url = url
        self.temperature = temperature
        self.stream = stream

    @property
    @abstractmethod
    def llm_type(self) -> str:
        """return llm type defined in llm_utils.LLMType"""
        pass

    @abstractmethod
    async def invoke(self, prompt: Union[list, str]) -> tuple:
        """llm invoke"""
        pass

    async def invoke_with_tools(self, prompt: Union[list, str], tools: list = None) -> tuple:
        """llm invoke with tools, default fallback to invoke (tools ignored)"""
        return await self.invoke(prompt)


def call_text_post(url, data, headers):
    """
    call llm in non-stream
    """
    with create_requests_session(ssl_context=get_ssl_context()) as session:
        result = session.request('POST', url, headers=headers, data=json.dumps(data), timeout=COMMON_LLM_TIMEOUT)
        if result.status_code != 200:
            raise ModelServiceException(f"model service return status_code: {result.status_code}")
        response = json.loads(result.text)
        if 'error_code' in response and str(response['error_code']) == '5001':
            raise ThirdPartyLLMException(response['message'])
        if 'error_code' in response and str(response['error_code']) == '6001':
            raise ModelServiceException(response['message'])
        logging.info(f"LLM Response:\n{response}")
        metrics = response["usage"]
        finish_message = response["choices"][0]["message"]
        finish_reason = response["choices"][0]["finish_reason"]
        total_token = metrics['completion_tokens']
        ft = None
    return finish_message, finish_reason, ft, metrics, total_token


def call_stream_post(url, data, headers, final_answer, start, total_token):
    """
    call llm in stream
    """
    with create_requests_session(ssl_context=get_ssl_context()) as session:
        response = session.request('post', url, headers=headers, data=json.dumps(data),
                                   stream=True, timeout=STREAM_LLM_TIMEOUT)
        if response.status_code != 200:
            raise ModelServiceException(f"model service return status_code: {response.status_code}")
        response.encoding = 'utf-8'
        for line in response.iter_lines(decode_unicode=True):
            data = line.replace("data: ", "")
            if data in ('', '[DONE]'):
                continue
            try:
                data = json.loads(str(data))
            except json.decoder.JSONDecodeError:
                logging.error("error data: %s" % data)
            if 'error_code' in data and str(data['error_code']) == '5001':
                raise ThirdPartyLLMException(data['message'])
            if 'error_code' in data and str(data['error_code']) == '6001':
                raise ModelServiceException(data['message'])
            choice = data['choices'][0]
            if choice["finish_reason"]:
                metrics = data['usage']
                break
            content = choice["delta"]["content"]
            final_answer += content
            total_token += 1
            if total_token == 2:
                ft = time.time() - start
    return final_answer, choice["finish_reason"], ft, metrics, total_token
