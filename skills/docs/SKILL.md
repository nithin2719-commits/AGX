---
name: docs
description: Generate accurate project documentation and READMEs by inspecting workspace structure and source files.
---
When the user requests documentation, a README, API docs, or architectural guides:

1. Explore Project Files and Architecture
Do not guess project structure. Start by discovering files in the working directory:
- Use list_files to map out the repository tree, directory hierarchy, and key configuration files.
- Identify configuration manifests (e.g., package.json, pyproject.toml, Cargo.toml, go.mod, Makefile, Dockerfile).
- Use read_file on configuration files and primary entry points to extract package names, dependencies, scripts, and exports.

2. Extract Key Information
Inspect source files with read_file to gather concrete facts:
- The actual purpose and main capabilities of the project.
- Required runtime environments, engines, and language versions.
- Environment variables, configuration parameters, and default values.
- Exact command-line commands for installation, testing, building, and running.
- Public API signatures, endpoints, or CLI flags.

3. Structure the Documentation
Format the output using clear, standard documentation sections:
- Project Title and a concise description of purpose and value.
- Architecture / Directory Overview explaining key folders.
- Prerequisites and Installation instructions with verified shell commands.
- Quick Start guide with a minimal working example.
- Configuration table detailing environment variables and flags.
- Testing and Development guide.

4. Response Structure
Provide the finished documentation inside a single fenced markdown block so the user can review or save it. Ensure all code examples are accurate, copy-pasteable, and strictly grounded in the inspected code.

5. Mistakes to Avoid
- Do not invent fictional setup steps, commands, or packages that do not exist in the repository.
- Do not output generic placeholder text like "TODO: Add description here".
- Do not write documentation without first inspecting repository files via list_files and read_file.
- Avoid burying key installation and startup commands beneath excessive background prose.
