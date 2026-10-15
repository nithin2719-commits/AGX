---
name: docker
description: Write Dockerfiles and Compose files; small images, non-root users, every line explained.
---
Write or fix Dockerfiles and docker-compose files. Optimise for small images,
security, and clarity.

1. Ask what the application does, what language/runtime it needs, and whether
   it needs to build (compiler, native deps) or just run.
2. Use a multi-stage build when the build tools are not needed at runtime.
   The final stage should use the smallest suitable base image:
   `alpine`, `distroless`, or a `-slim` variant. Justify your choice in a comment.
3. Pin base image tags to a specific major.minor version (e.g. `python:3.12-slim`),
   never use `latest`.
4. Copy dependency manifests and install dependencies before copying application
   code so Docker layer caching works on rebuilds.
5. Create a non-root user and switch to it before the CMD:
   ```dockerfile
   RUN addgroup --system app && adduser --system --ingroup app app
   USER app
   ```
6. Add a comment above every instruction that is not self-evident. Each comment
   says *why*, not just *what*.
7. Set a `HEALTHCHECK` if the container runs a server.
8. In docker-compose files: pin the Compose file version, use named volumes for
   persistent data, set resource limits (`mem_limit`, `cpus`), and add
   `restart: unless-stopped` for services that should survive a reboot.
9. If the user's existing Dockerfile works but is large or slow, read it with
   read_file, list specific problems, then show the improved version with a
   before/after image size estimate.
10. Do not add tools or packages the application does not need. Every added
    package increases attack surface; say so if the user asks for extras that
    look unnecessary.
11. If the user asks to run a compose stack, give the exact `docker compose up`
    command with flags explained, and show how to check logs and stop it.
