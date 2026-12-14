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
import logging
import time
import traceback
import re
from asyncio import Queue
from enum import Enum
from typing import List, TYPE_CHECKING, Optional, Dict, Any, Union, Type

from pydantic import BaseModel, ConfigDict, Field

from GaussMaster import global_vars
from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.agents.actions.user_requirement import UserRequirement
from GaussMaster.multiagents.agent_core.agents.strategy.planner import Planner, PlanReactMode
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.base.base_env import Environment
from GaussMaster.multiagents.agent_core.base.memory.conversation import AgentMemory
from GaussMaster.multiagents.agent_core.base.memory.message import MessageQueue, Message, CollaborateMessage
from GaussMaster.multiagents.agent_core.base.plan.plan import Task, Plan, StageResult
from GaussMaster.multiagents.agent_core.prompts.base_prompt import PREFIX_TEMPLATE_ZH, THINK_TEMPLATE_ZH, THINK_TEMPLATE
from GaussMaster.multiagents.agent_core.utils.exception_helper import stream_exception_catcher
from GaussMaster.multiagents.agent_core.utils.output_parse_util import AgentFinish
from GaussMaster.multiagents.agent_core.utils.utils import convert_to_string

if TYPE_CHECKING:
    pass


class AgentReactMode(str, Enum):
    STATIC_REACT = "static_react"  # LLM reasoning next action
    DYNAMIC_REACT = "dynamic_react"  # LLM reasoning plan with each action
    BY_ORDER = "by_order"  # Execute actions in a predefined order

    @classmethod
    def values(cls):
        return list(cls)


class AgentContext(BaseModel):
    """Agent Runtime Context"""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    env: "Environment" = Field(default=None, exclude=True)  # agent environment information
    msg_buffer: MessageQueue = Field(
        default_factory=MessageQueue, exclude=True
    )  # save messages from other agents
    memory: AgentMemory = Field(default=None)  # memory is used to record historical reasoning processes

    state: int = Field(default=-1)  # Used to mark the advancement status of the action list,-1 indicates the end
    todo: Action = Field(default=None, exclude=True)
    news: List[Message] = Field(default=[], exclude=True)  # Store each observed message
    react_mode: AgentReactMode = (
        AgentReactMode.STATIC_REACT
    )
    max_loop: int = 1

    @property
    def history(self) -> List[Message]:
        """Get history context"""
        return self.memory.history


class BaseAgent(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    # profile
    name: str
    goal: str = ""  # can be user requirement
    profile: str = ""  # role description
    desc: str = ""  # full description

    states: List[str] = []
    actions: List[Action] = Field(default=[], validate_default=True)
    ac: AgentContext = Field(default_factory=AgentContext, exclude=True)
    addresses: str = ""
    # Map corresponding action sequences according to different messages
    action_router: Dict[str, List[Action]] = Field(default=dict())

    recovered: bool = False  # Record actions that need to be re-executed
    latest_observed_msg: Optional[Message] = None  # Record the latest message observed during the outage

    llm: str = Field(..., exclude=True)
    planners: Dict[Task, Planner] = Field(default={})
    echo_queue: Queue = Field(default=None)

    def __init__(self, **data: Any):
        super().__init__(**data)
        self.init_memory()
        self.check_addresses()
        if not self.ac.env:
            self.echo_queue = Queue()

    @classmethod
    def description(cls):
        return cls.model_fields["desc"].default

    @property
    def back_queue(self):
        if self.ac.env:
            return self.ac.env.back_queue
        else:
            return self.echo_queue

    def check_addresses(self):
        """Agent identification"""
        if not self.addresses:
            self.addresses = self.name if self.name else convert_to_string(self)
        return self

    def _reset(self):
        """Reset action information"""
        self.states = []
        self.actions = []

    @property
    def _setting(self):
        """Agent setting"""
        return f"{self.name}({self.desc})"

    def get_setting(self):
        return self._setting

    @property
    def prefix(self):
        """Role prefix"""
        if self.desc:
            return self.desc
        return PREFIX_TEMPLATE_ZH.format(**{"profile": self.profile, "name": self.name, "goal": self.goal})

    def _init_action(self, action: Action):
        """Initial action"""
        action.set_llm(self.llm)
        action.set_prefix(self.prefix)

    def set_actions(self, actions: List[Union[Action, Type[Action]]]):
        """Add action to the agent"""
        self._reset()

        for action in actions:
            i = action
            # Make sure the action is instantiated
            if not isinstance(action, Action):
                i = action()
            self._init_action(i)
            self.actions.append(i)
            self.states.append(f"{len(self.actions) - 1}. {i}")

    def _set_react_mode(self, react_mode: str, max_react_loop: int = 1):
        """Set the role reasoning strategy.
        Different strategies determine how the agent chooses actions in the _think phase.
        """
        if react_mode not in AgentReactMode.values():
            raise ValueError(f"react_mode must be one of {AgentReactMode.values()}")
        self.ac.react_mode = react_mode
        if react_mode == AgentReactMode.STATIC_REACT:
            self.ac.max_loop = max_react_loop

    def init_memory(self):
        """Initialize role memory"""
        self.ac.memory = AgentMemory()

    def _action_router(self, routes: Dict[Type[Action], List]):
        """Set action router"""
        for watch in routes:
            self.action_router[watch.get_class_name()] = routes[watch]

    def set_env(self, env: "Environment"):
        """Set up the environment in which the agent works."""
        self.ac.env = env
        if env:
            env.set_addresses(self, self.addresses)

    @stream_exception_catcher
    async def run(self, with_message=None):
        """The main process of task execution is divided into observe, think and act"""
        if with_message:
            msg = None
            if isinstance(with_message, str):
                msg = Message(content=[with_message])
            elif isinstance(with_message, Message):
                msg = with_message
            elif isinstance(with_message, list):
                msg = Message(content=with_message)
            if msg and not msg.cause_by:
                msg.cause_by = UserRequirement.get_class_name()
            self.push_message(msg)

        if not await self._observe():
            # If no new messages are observed, suspend and wait
            logging.info(f"{self.name}: no news. waiting.")
            return

        rsp = await self.react()

        # The current task is completed, reset the next action
        self.set_todo(None)
        # Send the response message to the environment object, which forwards the message to the subscribers.
        self.publish_message(rsp)
        return rsp

    async def _think(self) -> bool:
        """Consider the next action, or return false if no further action is needed."""
        if len(self.actions) < 1:
            # If there is no action, no need to continue execution
            return False

        if len(self.actions) == 1:
            self._set_state(0)
            return True

        if self.recovered and self.ac.state >= 0:
            self._set_state(self.ac.state)
            self.recovered = False
            return True

        if self.ac.react_mode == AgentReactMode.BY_ORDER:
            if self.ac.max_loop != len(self.actions):
                self.ac.max_loop = len(self.actions)
            self._set_state(self.ac.state + 1)

            return 0 <= self.ac.state < len(self.actions)

        prompt = self.prefix
        template = THINK_TEMPLATE_ZH if global_vars.LANGUAGE == 'zh' else THINK_TEMPLATE
        prompt += template.format(
            context=self.ac.memory.get_messages_content(),
            steps="\n".join(self.states),
            n_states=len(self.states) - 1,
            last_state=self.ac.state,
        )

        output = await llm_call(prompt, self.llm)

        def parse_state_value(rsp: str) -> int:
            """Extract the final integer value"""
            pattern = r'-?\d+'
            numbers = re.findall(pattern, rsp.strip(), re.S)
            state = numbers[-1] if len(numbers) > 0 else "-1"
            if not state.isdigit() and state != "-1" or int(state) not in range(-1, len(self.states)):
                logging.warning(f"Invalid value of state, state={state!r}, will be set to -1")
                return -1
            else:
                state = int(state)
            return state

        next_state = parse_state_value(output)
        self._set_state(next_state)
        return self.ac.todo is not None

    async def _act(self) -> Message:
        if self.ac.todo is None:
            logging.warning(f"{self.name}: todo is None, skip action.")
            return CollaborateMessage(content=["No actions taken yet"],
                                      send_from=self.name,
                                      created_at=int(time.time() * 1000))
        logging.info(f"{self.name}: to do {self.ac.todo}({self.ac.todo.goal})")
        response = await self.ac.todo.run(self.ac.history)
        if isinstance(response, AgentFinish):
            msg = Message(
                content=[response.return_values],
                role=self._setting,
                cause_by=self.ac.todo.get_class_name(),
                send_from=self.name,
            )
        elif isinstance(response, str):
            msg = Message(
                content=[response],
                role=self._setting,
                cause_by=self.ac.todo.get_class_name(),
                send_from=self.name,
            )
        elif isinstance(response, Message):
            msg = response
        else:
            raise TypeError(f"The output format of {self.ac.todo} is abnormal")
        await self.ac.memory.add_message(msg)

        return msg

    async def _expert_observe(self, news):
        if not news:
            return
        msg = news[-1]
        self.set_actions(self.action_router.get(msg.cause_by, {}))

    async def _observe(self):
        """Subscribe to the messages that the agent is interested in."""
        msg = []
        if self.recovered:
            # If there is a message that needs to be executed repeatedly, it will be processed first.
            msg = [self.latest_observed_msg] if self.latest_observed_msg else []
        if not msg:
            msg = self.ac.msg_buffer.pop_all()

        # Subscribe to the messages of interest.
        self.ac.news = [
            m
            for m in msg
            if (m.cause_by in self.action_router or self.name in m.send_to) and m not in self.ac.memory.history
        ]

        # Store message
        await self.ac.memory.add_batch(msg)

        await self._expert_observe(self.ac.news)

        self.latest_observed_msg = self.ac.news[-1] if self.ac.news else None  # record the latest observed msg

        news_content = [f"{i.send_from}: {i.to_string()[:20]}..." for i in self.ac.news]
        if news_content:
            logging.debug("%s observed: %s", self.name, news_content)
        return len(self.ac.news)

    def publish_message(self, msg):
        if not msg:
            return
        if not self.ac.env:
            return
        logging.debug("%s publish message: %s...", self.name, msg.to_string()[:20])
        self.ac.env.publish_message(msg)

    def push_message(self, message):
        if not message:
            return
        self.ac.msg_buffer.push(message)

    def set_todo(self, value: Union[Action, None]):
        self.ac.todo = value

    def _set_state(self, state: int):
        self.ac.state = state
        self.set_todo(self.actions[self.ac.state] if state >= 0 else None)

    @staticmethod
    def _get_useful_record(planner: Planner):
        return planner.get_useful_memories(exclude_field={"tool", "code", "is_success", "is_finished"})

    async def react(self, task=None) -> Message:
        """Select the corresponding strategy to start the task"""
        if self.ac.react_mode in (AgentReactMode.STATIC_REACT, AgentReactMode.BY_ORDER):
            msg = await self._static_react()
        elif self.ac.react_mode == AgentReactMode.DYNAMIC_REACT:
            msg = await self._react(task)
        else:
            raise ValueError(f"Unsupported react mode: {self.ac.react_mode}")
        self._set_state(-1)
        return msg

    async def _static_react(self) -> Message:
        """Reasoning and executing action within a certain action set."""
        cur_action = 0
        msg = CollaborateMessage(content=["No actions taken yet"],
                                 send_from=self.name,
                                 created_at=int(time.time() * 1000))  # init msg
        while cur_action < self.ac.max_loop:
            # reasoning
            todo = await self._think()
            if not todo:
                break
            # action
            logging.debug("%s: state=%s, will do %s", self.name, self.ac.state, self.ac.todo)
            msg = await self._act()
            cur_action += 1
        return msg

    async def _act_on_stage(self, planner: Planner) -> StageResult:
        """The specific implementation of each step in the execution plan
         requires subclasses to implement it in combination with business characteristics"""
        raise NotImplementedError

    async def _react(self, task: Task = None) -> Message:
        """ Each plan supports two reasoning modes: react and plan_and_act
        react，think -> act -> think -> ...
        plan_and_act, plan -> act -> act -> ...
        """
        # create initial plan and update it until confirmation
        if task:
            planner = self.planners.get(task)
        else:
            # Common scenarios
            task = Task(goal=self.goal)
            planner = Planner(plan=Plan(goal=self.goal),
                              mode=PlanReactMode.REACT,
                              user_requirement=self.goal,
                              llm=self.llm)
        try:
            await planner.update_plan(func_name=task.tool_chain if task else "", is_init=True)

            stage_loop = 1
            # Go through all the steps until completion
            while planner.current_stage and stage_loop <= planner.max_stage:
                stage_loop += 1
                stage = planner.current_stage
                logging.info(f"{self.name} ready to take on stage {stage}")

                # take on current stage
                stage_result: StageResult = await self._act_on_stage(planner)

                # process the result, such as reviewing, plan updating
                await planner.process_stage_result(stage_result, stage_loop)

            logging.debug("%s: Task [%s] execution completed", self.name, task.goal)
            # Set the task completion flag to avoid subsequent execution
            task.completed = True

            rsp = self._get_useful_record(planner)

            return CollaborateMessage(content=[task.goal, rsp])
        except Exception as e:
            # Is there a better strategy after the task fails?
            task.completed = True
            planner.report.add(f"任务执行失败：{e}")

            error_info = traceback.format_exc()
            logging.error(error_info)
            logging.error(f"Task [{task.goal}] failed to execute: {e}")
            return CollaborateMessage(content=[task.goal, f"任务执行失败：{e}"])


Environment.model_rebuild()
