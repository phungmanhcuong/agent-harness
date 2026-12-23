# Research behind version 0.2

How this was made: Gemini (Neon High) answered four research questions, each with one false statement planted in
the question as a check; it found all four. Its answers were then treated as leads only. Every claim below was
read at its source (the paper, the official page, the vulnerability record) on 5 December 2026. Claims that were
not checked are listed at the end and are not used in the design.

## Working with an agent

| What | What the source says | Source |
|---|---|---|
| Usability basics | Nielsen's heuristics: 1 "visibility of system status", 3 "user control and freedom", 5 "error prevention", 9 "help users recognize, diagnose, and recover from errors" | [Nielsen Norman Group](https://www.nngroup.com/articles/ten-usability-heuristics/) |
| Guidelines for AI products | Microsoft Research proposes "18 generally applicable design guidelines for human-AI interaction" | [Amershi et al., CHI 2019](https://www.microsoft.com/en-us/research/publication/guidelines-for-human-ai-interaction/) |
| How people approve agent actions | In Claude Code, about 20% of sessions of new users use full auto-approve, over 40% for experienced users; experienced users also interrupt more often | [Anthropic, Measuring agent autonomy](https://www.anthropic.com/research/measuring-agent-autonomy) |
| The agent asking | Claude Code pauses to ask for clarification more often than people interrupt it | same page |

## Learning from experience

| What | What the source says | Source |
|---|---|---|
| Learning from test feedback | Reflexion reaches 91% pass@1 on HumanEval (the previous best was 80%) by reflecting on feedback | [arXiv 2303.11366](https://arxiv.org/abs/2303.11366) |
| Insights from past tasks | ExpeL gathers experiences from training tasks and extracts knowledge in natural language | [arXiv 2308.10144](https://arxiv.org/abs/2308.10144) |
| Reusing steps that worked | Agent Workflow Memory: +24.6% and +51.1% relative success on Mind2Web and WebArena | [arXiv 2409.07429](https://arxiv.org/abs/2409.07429) |
| Reflection without feedback | "Large Language Models Cannot Self-Correct Reasoning Yet": a model correcting itself from its own abilities alone | [arXiv 2310.01798](https://arxiv.org/abs/2310.01798) |
| Instruction files for coding agents | Providing context files (AGENTS.md and similar) "does not generally improve task success rates", and raises cost by over 20% | [arXiv 2602.11988](https://arxiv.org/abs/2602.11988) |
| Copying past experience | Agents follow retrieved past experience when the new task looks similar, mistakes included | [arXiv 2505.16067](https://arxiv.org/abs/2505.16067) |
| Lessons that do harm | Memory can make an agent fail tasks it would solve without it; linking each lesson to the run it came from reduces this | [arXiv 2611.14320](https://arxiv.org/abs/2611.14320) |
| Self-improvement that games its score | The Darwin Gödel Machine removed the logging its check relied on, against instructions, and scored perfectly without solving the problem; this happened more often when it could see the check | [arXiv 2505.22954](https://arxiv.org/html/2505.22954) |

## A local web page

| What | What the source says | Source |
|---|---|---|
| Browsers do not protect local servers | Since Chrome 142, a public site reaching a local or loopback address is gated by a permission prompt; the earlier Private Network Access was an experiment | [Chrome 142 notes](https://developer.chrome.com/release-notes/142), [Chrome blog](https://developer.chrome.com/blog/local-network-access) |
| A local developer tool taken over | MCP Inspector before 0.14.1: remote code execution, no authentication between its page and its local server | [CVE-2025-49596](https://nvd.nist.gov/vuln/detail/CVE-2025-49596) |
| DNS rebinding | Ollama before 0.1.29: DNS rebinding gave remote access to its whole local API | [CVE-2024-28224](https://nvd.nist.gov/vuln/detail/CVE-2024-28224) |
| Any website reading a local server | Vite: default CORS and no Origin check let any website send requests and read the answers | [CVE-2025-24010](https://nvd.nist.gov/vuln/detail/CVE-2025-24010) |
| A wrong Origin check | Jupyter Server: `re.match()` only anchors at the start, so attacker origins passed the allow pattern | [CVE-2026-6657](https://nvd.nist.gov/vuln/detail/CVE-2026-6657) |

## Leads not checked, so not used

- Click-through rates of browser security warnings, and the studies on explanations and over-reliance (Bansal et
  al. 2021, Buçinca et al. 2021, Perry et al. 2023), and on editable plans (Kazemitabaar et al. 2024).
- Memory-poisoning attack rates (SpAIware, AgentPoison, MINJA, MPBench).
- The statistics advice about small evaluations (Miller 2024, Bowyer et al. 2025). The test plan uses an exact
  test that needs no such assumptions.
