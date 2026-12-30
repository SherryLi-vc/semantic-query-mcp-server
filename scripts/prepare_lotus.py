"""Build an auditable text-only LOTUS sem_map subset from an exact upstream wheel.

The official package eagerly imports binary retrieval dependencies, including
artifacts outside this project's license policy. Do not import arbitrary wheels.
"""
import ast
import hashlib
import sys
import zipfile
from pathlib import Path

SHA = "4803bcba7a30d50095b0c6fc5036942ebd1cfceb42a3f907454892c11171fa89"
MODULES = {
    "lotus/types.py": ["LMOutput", "SemanticMapPostprocessOutput", "SemanticMapOutput", "ReasoningStrategy"],
    "lotus/templates/task_instructions.py": ["context_formatter", "user_message_formatter", "map_formatter"],
    "lotus/sem_ops/postprocessors.py": ["map_postprocess"],
    "lotus/sem_ops/sem_map.py": ["sem_map"],
}
HEADER = """# Derived from lotus-ai 1.2.4 (Apache-2.0). See LICENSE and ORIGIN.md.
# Modified packaging: retain text-only mapping definitions, remove unrelated
# imports, defer annotations, bind map_formatter locally, omit raw debug logs.
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Callable
"""

def build(path, out):
    import io
    blob = path.read_bytes()
    if hashlib.sha256(blob).hexdigest() != SHA:
        raise ValueError("unverified LOTUS wheel")
    parts = [HEADER]
    with zipfile.ZipFile(io.BytesIO(blob)) as wheel:
        for name, wanted in MODULES.items():
            source = wheel.read(name).decode()
            lines = source.splitlines()
            nodes = {n.name:n for n in ast.parse(source).body if isinstance(n,(ast.ClassDef,ast.FunctionDef))}
            for key in wanted:
                node = nodes[key]
                start = min([node.lineno]+[d.lineno for d in node.decorator_list])
                body = '\n'.join(lines[start-1:node.end_lineno])
                if key == 'sem_map':
                    body = body.replace('task_instructions.map_formatter(', 'map_formatter(')
                    body = '\n'.join(l for l in body.splitlines() if 'lotus.logger.debug(' not in l)
                    body = body.replace('    inputs = []', '''    if safe_mode or strategy is not None or cot_reasoning or examples_multimodal_data:
        raise ValueError("text-only LOTUS profile")
    inputs = []''')
                parts.append(body)
        code = '\n\n'.join(parts)+'\n'
        compile(code, "lotus_text", "exec")
        out.mkdir(parents=True, exist_ok=True)
        (out/'__init__.py').write_text(code)
        (out/'LICENSE').write_bytes(wheel.read('lotus_ai-1.2.4.dist-info/licenses/LICENSE'))
        for entry in wheel.namelist():
            if Path(entry).name.upper()=='NOTICE':
                (out/'NOTICE').write_bytes(wheel.read(entry))
        (out/'ORIGIN.md').write_text('# LOTUS text profile\n\nhttps://github.com/lotus-data/lotus\n\nlotus-ai 1.2.4 wheel SHA-256 '+SHA+'\n\n'+HEADER+'\n'+str(MODULES)+'\nOnly default sem_map is supported. No DataFrame, cache, cascade, retrieval, CoT, or safe-mode dependencies.\n')

if __name__=='__main__':
    build(Path(sys.argv[1]),Path(__file__).resolve().parents[1]/'src/semantic_query/_lotus_text')
