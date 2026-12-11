"""Owner: Xiaochen Bai. Agent backends connecting multi-role hooks to MemoryBackend and RuntimeContext."""

from evirecall.agents.llm import (
    DeclaredPricing,
    DeepSeekAgent,
    OpenAICompatibleConfig,
    make_deepseek_agent,
)
from evirecall.agents.smurfs import (
    SmurfsEvidenceAgent,
    make_smurfs_agent,
    make_smurfs_always_verify_agent,
    make_smurfs_jev_agent,
)

__all__ = [
    "DeclaredPricing",
    "DeepSeekAgent",
    "OpenAICompatibleConfig",
    "SmurfsEvidenceAgent",
    "make_deepseek_agent",
    "make_smurfs_agent",
    "make_smurfs_always_verify_agent",
    "make_smurfs_jev_agent",
]
