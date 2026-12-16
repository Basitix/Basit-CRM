FROM evoapicloud/evolution-api:v2.3.8

WORKDIR /evolution

COPY patches ./patches

# Upgrade Baileys from 7.0.0-rc.9 to 7.0.0-rc14 and apply:
# - companion_reg_refresh QR pairing + link_code_companion_reg guard (#2727 / #2759)
# - <status> stanza acknowledgement fix (v2.3.8 / #2788)
RUN npm install --no-save --ignore-scripts --no-audit --no-fund baileys@7.0.0-rc14 && \
    ./node_modules/.bin/patch-package --error-on-fail
