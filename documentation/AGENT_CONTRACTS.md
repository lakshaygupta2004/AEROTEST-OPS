# Agent Contracts

## Requirement Agent

- Input: story key and summary
- Output: requirement objects with traceable IDs
- Safety: must not fetch Jira independently in the demonstration path

## Test Generation Agent

- Input: validated requirement set
- Output: scenario objects with requirement IDs and readiness status

## Test Case Agent

- Input: scenario objects
- Output: concrete test case records

## Automation Agent

- Input: test cases
- Output: file impact summary and approval-ready plan

## Execution Agent

- Input: browser and story context
- Output: execution status and evidence log path

## Report Agent

- Input: story and execution outputs
- Output: final report bundle summary
