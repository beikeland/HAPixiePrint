# Envelope Merge - Home Assistant app

Custom repository for the Home Assistant App Store.

1. Push this folder to GitHub (edit `YOUR-USER` and `YOUR NAME` in `repository.yaml` and `config.yaml`).
2. In Home Assistant: **Settings > Apps > App Store > menu (three dots) > Repositories**, add the repository URL.
3. Install **Envelope Merge**, start it, open **Envelopes** in the sidebar.

Without a prebuilt `image:` in `config.yaml` the Supervisor builds the Dockerfile on the host (libpostal
compile, several minutes). For faster installs publish multi-arch images to ghcr.io and add
`image: ghcr.io/YOUR-USER/{arch}-envelope-merge` to `config.yaml`.

Local run without Home Assistant:

    cd envelope_merge/app && pip install -r ../requirements.txt
    CONFIG_DIR=./cfg DATA_DIR=./data uvicorn server:app --port 8099
