# AGX in a container

For macOS, and for anyone who wants the CTF tools without installing them. The image has AGX, its Python libraries, the
technique notes and the usual tools (gdb, binwalk, tshark, sqlmap, hashcat, john and more). It is about 2.6 GB.

```bash
git clone https://github.com/nithin2719-commits/AGX.git && cd AGX
podman build -t agx .
podman run --rm --security-opt seccomp=unconfined --security-opt unmask=ALL agx demo
```

The last line makes a small challenge and solves it, without a key and without a model.

With Docker, the options are named differently:

```bash
docker build -t agx .
docker run --rm --security-opt seccomp=unconfined --security-opt systempaths=unconfined agx demo
```

On Ubuntu hosts Docker may need `--security-opt apparmor=unconfined` as well. The Podman commands are tested; the Docker
ones follow its documentation and have not been run by us yet. Tell us if one does not work.

## Solving challenges

Keep your keys and results in volumes, and give the container your folder of challenge files:

```bash
alias agxc='podman run --rm -it --security-opt seccomp=unconfined --security-opt unmask=ALL \
  -v agx-data:/home/agx/data -v agx-runs:/home/agx/ctf_runs -v "$PWD:/files:ro" agx'

agxc key nvidia
agxc ctf "Baby RSA. n, e and c are in the file" /files/chal.txt
agxc ctf auto https://ctf.example.org
```

## Why the two options

The solver runs every command of a challenge in a sandbox of its own ([bubblewrap](https://github.com/containers/bubblewrap)),
which sees neither your keys nor AGX itself. A container normally may not create such a sandbox inside itself, and
these options allow it. They loosen the wall between the container and your computer a little, and in return keep the
challenge away from the keys inside the container. **Do not** use `--privileged`: it is not needed and removes that wall.

The dashboard, voice and desktop control are made for running on the computer itself and are not set up here.
