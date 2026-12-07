# -*- coding: utf-8 -*-
"""Example LLM settings — copy this file to llm_config.py (git-ignored).

    copy llm_config.example.py llm_config.py

Then fill in your OpenAI-compatible LLM server details. Environment
variables LLM_ENDPOINT / LLM_API_KEY / LLM_MODEL take precedence.
"""
LLM_ENDPOINT = "http://localhost:8000/v1"   # your LLM server base URL
LLM_API_KEY = "sk-..."                      # your API key
LLM_MODEL = "your/model-name"               # model id on that server
