"""MsPatient dynamic chain port; explicit scoped context and sourced fallbacks."""
import logging
from .backbone import random, active
from collections.abc import Callable
from pathlib import Path
from .anna_agent_template import prompt_template
from .backbone import get_openai_client
from .backbone import registry
from .complaint_chain import gen_complaint_chain
from .complaint_elicitor import switch_complaint, transform_chain
from .emotion_modulator import emotion_modulation
from .event_trigger import event_trigger, situationalising_events
from .fill_scales import fill_scales, fill_scales_previous
from .memory.store import LanceMemoryStore
from .querier import is_need, query
from .short_term_memory import summarize_scale_changes
from .style_analyzer import analyze_style
logger = logging.getLogger(__name__)

class MsPatient:

    def __init__(self, portrait: dict, report: dict, previous_conversations: list, progress_callback: Callable[[str, str], None] | None=None):
        self._progress_callback = progress_callback
        self.last_turn_context: dict = {}
        self.configuration = {}
        self.portrait = portrait
        self.configuration['gender'] = self.portrait['gender']
        self.configuration['age'] = self.portrait['age']
        self.configuration['occupation'] = self.portrait['occupation']
        self.configuration['marriage'] = self.portrait['martial_status']
        self.report = report
        self.previous_conversations = previous_conversations
        self.case_id = self.portrait.get('_case_id', 'default-case')
        self.seeker_id = self.portrait.get('_seeker_id', self.case_id)
        self._report_progress('memory', 'Indexing long-term memory')
        self._setup_long_term_memory()
        self._report_progress('previous scales', 'Estimating baseline BDI/GHQ/SASS')
        (self.p_bdi, self.p_ghq, self.p_sass) = fill_scales_previous(self.portrait, self.report)
        self.conversation = []
        self.messages = []
        self._report_progress('complaint chain', 'Generating complaint trajectory')
        self.complaint_chain = gen_complaint_chain(self.portrait)
        self._report_progress('trigger', 'Sampling recent triggering event')
        self.event = event_trigger(self.portrait)
        self._report_progress('situation', 'Building current life situation')
        self.situation = situationalising_events(self.portrait)
        self.configuration['situation'] = self.situation
        self._report_progress('style', 'Analyzing seeker speaking style')
        self.style = analyze_style(self.portrait, self.previous_conversations)
        self.configuration['style'] = self.style
        self.configuration['status'] = ''
        seeker_utterances = [utterance['content'] for utterance in self.previous_conversations if utterance['role'] == 'Seeker']
        if seeker_utterances:
            k = 3 if len(seeker_utterances) >= 3 else len(seeker_utterances)
            self.configuration['statement'] = random.choices(seeker_utterances, k=k)
        else:
            self.configuration['statement'] = [self.portrait['_initial_statement']]
        self._report_progress('current scales', 'Estimating current BDI/GHQ/SASS')
        (self.bdi, self.ghq, self.sass) = fill_scales(prompt_template.format(**self.configuration))
        scales = {'p_bdi': self.p_bdi, 'p_ghq': self.p_ghq, 'p_sass': self.p_sass, 'bdi': self.bdi, 'ghq': self.ghq, 'sass': self.sass}
        self._report_progress('status', 'Summarizing scale changes')
        self.status = summarize_scale_changes(scales)
        self.configuration['status'] = self.status
        self.system = prompt_template.format(**self.configuration)
        self.chain_index = 1
        self.client = get_openai_client()
        self._report_progress('ready', 'Seeker simulation is ready')

    def _report_progress(self, stage: str, detail: str) -> None:
        if self._progress_callback:
            self._progress_callback(stage, detail)

    def _setup_long_term_memory(self):
        self.memory_store = active().store

    def chat(self, message):
        self.conversation.append({'role': 'Counselor', 'content': message})
        self.messages.append({'role': 'user', 'content': message})
        try:
            emotion = emotion_modulation(self.portrait, self.conversation)
            self.chain_index = switch_complaint(self.complaint_chain, self.chain_index, self.conversation)
            logger.debug('complaint_chain: %s', self.complaint_chain)
            transformed_chain = transform_chain(self.complaint_chain)
            if transformed_chain:
                self.chain_index = min(max(self.chain_index, min(transformed_chain)), max(transformed_chain))
            if self.chain_index in transformed_chain:
                complaint = transformed_chain[self.chain_index]
            else:
                logger.warning(f'chain_index {self.chain_index} 超出范围，使用默认complaint')
                complaint = self.portrait['_initial_statement']
            self.last_turn_context = {'emotion': emotion, 'complaint_stage': self.chain_index, 'complaint': complaint, 'memory_used': False}
            if is_need(message):
                sup_information = query(message, self.previous_conversations, self.report)
                self.last_turn_context['memory_used'] = bool(sup_information)
                messages = [{'role': 'system', 'content': self.system}] + self.messages + [{'role': 'user', 'content': f'当前的情绪状态是：{emotion}，当前的主诉是：{complaint}，涉及到之前疗程的信息是：{sup_information}'}]
                logger.debug('chat messages with memory: %s', messages)
                response = self.client.chat.completions.create(model=registry.get('anna_engine_config').model_name, messages=messages)
            else:
                messages = [{'role': 'system', 'content': self.system}] + self.messages + [{'role': 'user', 'content': f'当前的情绪状态是：{emotion}，当前的主诉是：{complaint}'}]
                logger.debug('chat messages: %s', messages)
                response = self.client.chat.completions.create(model=registry.get('anna_engine_config').model_name, messages=messages)
            if response.choices and len(response.choices) > 0:
                response_content = response.choices[0].message.content
            else:
                logger.warning('OpenAI API返回空的choices数组，使用默认响应')
                response_content = ''
            self.conversation.append({'role': 'Seeker', 'content': response_content})
            self.messages.append({'role': 'assistant', 'content': response_content})
            return response_content
        except Exception as err:
            logger.exception('Chat generation failed: %s', err)
            return ''
