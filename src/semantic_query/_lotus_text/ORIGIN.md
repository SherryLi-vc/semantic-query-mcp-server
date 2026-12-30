# LOTUS text profile

https://github.com/lotus-data/lotus

lotus-ai 1.2.4 wheel SHA-256 4803bcba7a30d50095b0c6fc5036942ebd1cfceb42a3f907454892c11171fa89

# Derived from lotus-ai 1.2.4 (Apache-2.0). See LICENSE and ORIGIN.md.
# Modified packaging: retain text-only mapping definitions, remove unrelated
# imports, defer annotations, bind map_formatter locally, omit raw debug logs.
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Callable

{'lotus/types.py': ['LMOutput', 'SemanticMapPostprocessOutput', 'SemanticMapOutput', 'ReasoningStrategy'], 'lotus/templates/task_instructions.py': ['context_formatter', 'user_message_formatter', 'map_formatter'], 'lotus/sem_ops/postprocessors.py': ['map_postprocess'], 'lotus/sem_ops/sem_map.py': ['sem_map']}
Only default sem_map is supported. No DataFrame, cache, cascade, retrieval, CoT, or safe-mode dependencies.
