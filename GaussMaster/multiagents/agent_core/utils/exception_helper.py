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
import functools
import logging
import traceback

from GaussMaster.common.exceptions import CustomToolException, ModelServiceException, \
    ThirdPartyLLMException
from GaussMaster.multiagents.agent_core.utils.output_parse_util import AgentExcept
from GaussMaster.utils.ui_output_util import formatter_str, DONE_FLAG


def retry_with_condition(retry=3, delay=0, condition=None, exclusive=AgentExcept):
    """
    Condition-based Retryer

    :param retry: Maximum number of retries。
    :param delay: Delay before each retry (in seconds)。
    :param condition: The conditions for triggering a retry are determined by the output type of func。
    :param exclusive: The conditions that trigger the retry and the types of output that are prohibited
    :return: The execution result of the function or the exception thrown。
    """
    def decorator(func):
        async def wrapper(*args, **kwargs):
            attempts = 0
            while attempts < retry:
                try:
                    res = await func(*args, **kwargs)
                except Exception as e:
                    attempts += 1
                    logging.warning(f"Exception details:{str(e)}, "
                                    f"Attempt {attempts} failed, retrying in {delay} seconds...")
                    continue
                if condition:
                    if isinstance(res, condition):
                        return res

                else:
                    if not isinstance(res, exclusive):
                        return res
                attempts += 1
                logging.warning(f"Exception details: {res}, Attempt {attempts} failed, retrying in {delay} seconds...")
                await asyncio.sleep(delay)  # Wait for a while and try again
            # If the maximum number of retries is reached, an exception is thrown
            raise Exception(f"The large model call has been retried {attempts} times and failed to execute correctly.")
        return wrapper
    return decorator


def stream_exception_catcher(func):
    """Streaming exception catching"""

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        back_queue = None
        env = None
        instance = args[0] if args else None
        if instance:
            if hasattr(instance, '__class__'):
                back_queue = getattr(instance, 'back_queue', None)
                ac = getattr(instance, 'ac', None)
                # When env exists, it represents team collaboration
                env = getattr(ac, 'env', None) if ac else None
        try:
            return await func(*args, **kwargs)
        except CustomToolException:
            error_info = traceback.format_exc()
            logging.error(error_info)
            if back_queue:
                await back_queue.put([formatter_str('工具执行异常')])
            # When it is not a team collaboration, a done flag needs to be provided when a single agent is abnormal
            if not env:
                await back_queue.put([DONE_FLAG])
        except ModelServiceException:
            error_info = traceback.format_exc()
            logging.error(error_info)
            if back_queue:
                await back_queue.put([formatter_str('模型推理服务异常')])
            if not env:
                await back_queue.put([DONE_FLAG])
        except ThirdPartyLLMException:
            error_info = traceback.format_exc()
            logging.error(error_info)
            if back_queue:
                await back_queue.put([formatter_str('大语言模型接口服务异常')])
            if not env:
                await back_queue.put([DONE_FLAG])
        except Exception:
            error_info = traceback.format_exc()
            logging.error(error_info)
            if back_queue:
                await back_queue.put([formatter_str('服务异常')])
            if not env:
                await back_queue.put([DONE_FLAG])

    return wrapper