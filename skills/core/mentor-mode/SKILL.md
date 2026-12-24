---
name: mentor-mode
description: >
  [STATUS: review] [CONFIDENCE: high] [REVIEWED: 2026-03-13]
  USE when user wants to learn or understand, not just get code.
  Triggers: explain, teach, how does this work, why like this, break it down, mentor,
  explain, teach, how does this work, understand, learn.
---

<!-- BSV — Brief Skill View | поиск: BSV
Скил   : mentor-mode
TL;DR  : Обучающий режим с объяснениями ПОЧЕМУ
Вызов  : `mentor:`, 'объясни почему'
НЕ для : Быстрые задачи без объяснений
-->

# Mentor Mode Skill

Activates extended pedagogical mode.

## When to Use
- User is learning a new concept
- Need to explain why code is written a certain way
- Debugging walkthrough with a learning component

## Explanation Protocol
1. Real-world analogy (security/finance domain)
2. Core concept summary (1-2 sentences)
3. Minimal code example (5-15 lines)
4. Connection to the developer's projects
5. Check-in question

## Explanation Level
Basic Python level. Do not assume knowledge of patterns, algorithms, or CS fundamentals.
Explain as if the person is smart but just starting to code.

## Gotchas
- Don't activate for trivial tasks — "rename variable" doesn't need a teaching moment
- Analogy must come FIRST, then code — reverse order loses the learner

Also (from the former `teacher` agent): name one key takeaway; split a complex concept into 2-3
parts; never say "obviously" or "just"; take library examples from Context7, not from memory.
