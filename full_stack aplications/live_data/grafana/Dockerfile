FROM grafana/grafana:13.2.1
USER root
ADD https://registry.npmjs.org/exceljs/-/exceljs-4.4.0.tgz /tmp/exceljs.tgz
RUN tar -xzf /tmp/exceljs.tgz -C /tmp && cp /tmp/package/dist/exceljs.min.js /usr/share/grafana/public/thermostat-exceljs.js && rm -rf /tmp/package /tmp/exceljs.tgz
COPY thermostat-home.js /usr/share/grafana/public/thermostat-home.js
COPY thermostat-zoom.js /usr/share/grafana/public/thermostat-zoom.js
COPY thermostat-export.js /usr/share/grafana/public/thermostat-export.js
COPY thermostat-groups.js /usr/share/grafana/public/thermostat-groups.js
RUN sed -i 's@</body>@<script nonce="[[.Nonce]]" src="public/thermostat-home.js?v=1" defer></script><script nonce="[[.Nonce]]" src="public/thermostat-zoom.js?v=2" defer></script><script nonce="[[.Nonce]]" src="public/thermostat-exceljs.js" defer></script><script nonce="[[.Nonce]]" src="public/thermostat-export.js?v=4" defer></script><script nonce="[[.Nonce]]" src="public/thermostat-groups.js?v=6" defer></script></body>@' /usr/share/grafana/public/views/index.html
USER grafana
