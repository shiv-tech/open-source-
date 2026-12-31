# Attribution and distribution review

The MIT license in `LICENSE` is intended for original SensorFlow code and documentation. The repository owner must confirm the copyright holder, ownership, distribution name and compatibility with existing obligations before public release. This project has no relationship with the unrelated Python distribution named `sensorflow`.

Third-party software remains under its respective licenses. The JavaScript and font notices for the compiled dashboard are bundled in `third-party-licenses.txt` beside `index.html`. They include the applicable Inter and JetBrains Mono SIL Open Font Licenses, the React and TanStack Query MIT terms, Lucide icon terms, Apache ECharts, the embedded D3 notice, zrender, tslib and Tailwind CSS terms.

The optional JavaScript producer example uses Ajv and ajv-formats under MIT terms. Its lockfile also records fast-deep-equal, json-schema-traverse and require-from-string under MIT terms and fast-uri under BSD-3-Clause. The source archive includes the example and its lockfile. It does not bundle those npm packages.

The Apache ECharts upstream notice follows.

> Apache ECharts
> Copyright 2017-2026 The Apache Software Foundation
>
> This product includes software developed at
> The Apache Software Foundation (https://www.apache.org/).

The source references optional Python libraries and separately distributed container images. Check the exact dependency and operating system packages for each artifact. Database, broker and observability images have independent redistribution and service terms. In particular, review the chosen Redis, Grafana and TimescaleDB editions. Do not infer an MIT grant for these products from the repository license.

The compiled manual includes the MkDocs theme, Bootstrap, Bootswatch, Popper, Font Awesome and Lunr. License notices for the manual and the Mermaid renderer are retained in `docs/assets/manual-licenses.txt`.

Before distribution, review the generated notices and the lockfiles, collect a software bill of materials, retain notices in redistributed assets and confirm required source offers for any modified third-party component.
