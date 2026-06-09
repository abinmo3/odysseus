import json
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node binary not on PATH")


def _node_eval(source: str):
    result = subprocess.run(
        ["node", "--input-type=module", "-e", source],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def test_model_picker_keeps_same_model_on_distinct_endpoints():
    values = _node_eval(
        """
        import { collectModelPickerModels } from './static/js/modelPickerModels.js';
        const rows = collectModelPickerModels([
          {
            endpoint_id: 'oldv1',
            endpoint_name: 'localhost:11434',
            url: 'http://localhost:11434/v1/chat/completions',
            models: ['qwen3:8b'],
            models_display: ['qwen3:8b'],
            category: 'local',
            host: 'custom',
          },
          {
            endpoint_id: 'qwen3tls',
            endpoint_name: 'localhost:11434 qwen3 tools',
            url: 'http://localhost:11434/api/chat',
            models: ['qwen3:8b'],
            models_display: ['qwen3:8b'],
            category: 'local',
            host: 'custom',
          },
        ]);
        console.log(JSON.stringify(rows.map(r => ({
          mid: r.mid,
          endpointId: r.endpointId,
          url: r.url,
          epName: r.epName,
        }))));
        """
    )

    assert len(values) == 2
    assert {row["endpointId"] for row in values} == {"oldv1", "qwen3tls"}
    assert {row["url"] for row in values} == {
        "http://localhost:11434/v1/chat/completions",
        "http://localhost:11434/api/chat",
    }


def test_model_picker_still_dedupes_same_model_within_one_endpoint():
    values = _node_eval(
        """
        import { collectModelPickerModels } from './static/js/modelPickerModels.js';
        const rows = collectModelPickerModels([
          {
            endpoint_id: 'qwen3tls',
            endpoint_name: 'localhost:11434 qwen3 tools',
            url: 'http://localhost:11434/api/chat',
            models: ['qwen3:8b'],
            models_extra: ['qwen3:8b'],
          },
        ]);
        console.log(JSON.stringify(rows.map(r => r.endpointId + ':' + r.mid)));
        """
    )

    assert values == ["qwen3tls:qwen3:8b"]
