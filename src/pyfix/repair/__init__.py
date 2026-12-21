"""Reusable repair engines (3.3.0).

lexer      -- tolerant tokens that survive broken code
statements -- logical statements and candidate validation
delimiters -- one stack-based engine for (), [] and {}
blocks     -- colons, bodies, clause alignment, indentation
grammar    -- candidate edits for other syntax errors
names      -- scope-aware identifier correction
runtime    -- traceback-driven source repairs
"""
