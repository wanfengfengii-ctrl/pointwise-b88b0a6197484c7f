"""单块勘正（transcript reconciliation）领域逻辑。

本包实现 RECONCILE.md 约定的勘正口径：

* 勘正只替换一个已收块的词串，原块与原词保留；勘正稿按原块序重新编号，
  后续块的全局词号随之移位。
* 实际亮过的卡按实显顺序回配到勘正稿的连续前缀；每张卡占一个非空词段，
  词段要么与冻结词表中某条目的词段完全相同且卡文等于条目替读文字，
  要么是一个与卡文同文的单词（原样播读回退）。
* 一套完整分界是覆盖全部已显卡的一组相邻闭区间末词号。
* ``immediate`` 受理时用公布的统一规则选定一套；``editor`` 保留全部合法
  分界，由编辑按当前实显序确认一套。
"""

from dataclasses import dataclass
from typing import Iterable

from lexicon.matching import longest_match
from lexicon.validation import TermEntry


POLICY_IMMEDIATE = 'immediate'
POLICY_EDITOR = 'editor'
POLICIES = (POLICY_IMMEDIATE, POLICY_EDITOR)
DEFAULT_POLICY = POLICY_IMMEDIATE
POLICY_ENV = 'QIAO_RECONCILE_POLICY'


def resolve_policy(policy: str | None) -> str:
    if policy is None or policy == '':
        import os

        policy = os.environ.get(POLICY_ENV, DEFAULT_POLICY)
    if policy not in POLICIES:
        raise ValueError(f'unknown reconcile policy: {policy!r}')
    return policy


@dataclass(frozen=True)
class CorrectedChunk:
    chunk_no: int
    first_word: int
    last_word: int
    words: tuple[str, ...]


@dataclass(frozen=True)
class CorrectedDraft:
    """勘正稿：替换块后的完整词序及其块布局。"""

    lecture_id: str
    words: tuple[str, ...]
    final_word: int
    chunks: tuple[CorrectedChunk, ...]
    reconciled_chunk_no: int

    def slice_words(self, first_word: int, last_word: int) -> tuple[str, ...]:
        if last_word < first_word:
            return ()
        return self.words[first_word - 1:last_word]


@dataclass(frozen=True)
class IssuedCorrectedCard:
    text: str
    first_word: int | None
    last_word: int | None


@dataclass(frozen=True)
class NextCaseOutcome:
    """单个分界案从其覆盖末词之后接播的结果。"""

    status: str  # 'issued' | 'done'
    card: IssuedCorrectedCard | None = None


@dataclass(frozen=True)
class ReconciledNextDecision:
    status: str  # 'displayed' | 'waiting' | 'done'
    card: IssuedCorrectedCard | None = None


def segment_ends_for_card(
    card_text: str,
    start: int,
    draft: CorrectedDraft,
    terms: tuple[TermEntry, ...],
) -> tuple[int, ...]:
    """列出在 ``start`` 起、能产生 ``card_text`` 的所有非空词段末词号。

    两个合法来源（按 RECONCILE.md）：

    1. 冻结词表中任一 ``words`` 与该词段逐字相同且 ``text`` 等于卡文的条目；
    2. 长度为 1 且该原词与卡文逐字相同（原样单词）。

    结果按末词号升序去重。
    """
    ends: set[int] = set()
    for entry in terms:
        width = len(entry.words)
        end = start + width - 1
        if end > draft.final_word:
            continue
        if entry.text != card_text:
            continue
        if draft.words[start - 1:end] == entry.words:
            ends.add(end)
    if start <= draft.final_word and draft.words[start - 1] == card_text:
        ends.add(start)
    return tuple(sorted(ends))


def enumerate_boundaries(
    card_texts: Iterable[str],
    draft: CorrectedDraft,
    terms: tuple[TermEntry, ...],
) -> tuple[tuple[int, ...], ...]:
    """枚举全部完整回配分界。

    每个结果是与已显卡同序的末词号元组 ``(e1, ..., ek)``，
    第 i 张卡占区间 ``(prev+1 .. ei)``（prev 初始为 0），各段相邻且非空，
    并满足卡文产生规则。DFS 按每卡可选末词号升序展开，因此结果按
    字典序排列；``choose_immediate_boundary`` 取首套即公布的统一规则
    （最早、最短的合法定界，尽量贴近原词号）。
    """
    texts = tuple(card_texts)
    solutions: list[tuple[int, ...]] = []
    current: list[int] = []

    def visit(index: int, start: int) -> None:
        if index == len(texts):
            solutions.append(tuple(current))
            return
        for end in segment_ends_for_card(texts[index], start, draft, terms):
            current.append(end)
            visit(index + 1, end + 1)
            current.pop()

    visit(0, 1)
    return tuple(solutions)


def choose_immediate_boundary(
    boundaries: tuple[tuple[int, ...], ...],
) -> tuple[int, ...]:
    if not boundaries:
        raise ValueError('cannot choose a boundary without a complete rematch')
    return min(boundaries)


def intervals_for_choices(
    card_texts: tuple[str, ...],
    boundaries: tuple[tuple[int, ...], ...],
) -> tuple[tuple[list[int], ...], ...]:
    """按实显顺序汇总每张卡可能对应的闭区间（每个至少属于一套完整分界）。"""
    choices: list[list[list[int]]] = [[] for _ in card_texts]
    for ends in boundaries:
        previous = 0
        for index, end in enumerate(ends):
            choices[index].append([previous + 1, end])
            previous = end
    return tuple(tuple(sorted(intervals)) for intervals in choices)


def issue_corrected_at(
    draft: CorrectedDraft,
    terms: tuple[TermEntry, ...],
    cursor: int,
) -> NextCaseOutcome:
    """在勘正稿的 ``cursor`` 词号处按原直播规则取卡。

    勘正只可能在已记末尾后受理，勘正稿是闭合完整词序，因此不存在
    “开放输入仍可接成长词条”的待词情形；同起点取最长完整词条，
    没有匹配就输出一个原词。
    """
    if type(cursor) is not int or cursor < 1:
        raise ValueError('cursor must be a positive word number')
    if cursor > draft.final_word + 1:
        raise ValueError('cursor exceeds the corrected transcript extent')
    if cursor == draft.final_word + 1:
        return NextCaseOutcome('done')
    max_width = max((len(entry.words) for entry in terms), default=1)
    visible_end = min(draft.final_word, cursor + max_width - 1)
    words = draft.words[cursor - 1:visible_end]
    match = longest_match(words, 0, terms)
    if match is None:
        return NextCaseOutcome('issued', IssuedCorrectedCard(draft.words[cursor - 1], cursor, cursor))
    return NextCaseOutcome('issued', IssuedCorrectedCard(match.text, cursor, cursor + match.consumed - 1))


def decide_unbounded_next(
    card_texts: tuple[str, ...],
    draft: CorrectedDraft,
    terms: tuple[TermEntry, ...],
    boundaries: tuple[tuple[int, ...], ...] | None = None,
) -> ReconciledNextDecision:
    """未定界时的接播裁决。

    对每套合法分界从其末词之后分别按原规则取下一卡：

    * 所有案都走完（done）→ ``done``；
    * 各案下一卡同文且覆盖区间也相同 → 实显一次，带具体坐标；
    * 各案下一卡同文但覆盖不同 → 实显一次，坐标留空（各案区间均保留在
      合法分界集合中）；
    * 卡文不同、或只有部分案走完 → ``waiting``（HTTP 202 待办）。
    """
    if boundaries is None:
        boundaries = enumerate_boundaries(card_texts, draft, terms)
    if not boundaries:
        # 当前已显卡已无法回配（正常流程不会发生：每次实显都保持可回配）。
        return ReconciledNextDecision('waiting')
    outcomes = [
        issue_corrected_at(draft, terms, ends[-1] + 1)
        for ends in boundaries
    ]
    if all(outcome.status == 'done' for outcome in outcomes):
        return ReconciledNextDecision('done')
    issued = [outcome.card for outcome in outcomes if outcome.status == 'issued' and outcome.card is not None]
    if len(issued) != len(outcomes):
        return ReconciledNextDecision('waiting')
    texts = {card.text for card in issued}
    if len(texts) != 1:
        return ReconciledNextDecision('waiting')
    text = next(iter(texts))
    intervals = {(card.first_word, card.last_word) for card in issued}
    if len(intervals) == 1:
        first, last = next(iter(intervals))
        return ReconciledNextDecision('displayed', IssuedCorrectedCard(text, first, last))
    return ReconciledNextDecision('displayed', IssuedCorrectedCard(text, None, None))
