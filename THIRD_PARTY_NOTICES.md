# Licensing and third-party notices

The main license for original code, templates, tests, documentation and
original artwork in this repository is [MIT](LICENSE), copyright 2026
p-keminer. This includes the original Builder, deployment helpers and Pi4
Guacamole extensions, except for the separately identified material below.
The main license does not replace or remove any third-party license, copyright
notice, warranty disclaimer or attribution.

This is an **independent community project**. It is not an official product
of, affiliated with, sponsored by or endorsed by OffSec, the Kali Linux
project, the Apache Software Foundation, Raspberry Pi Ltd or the Xfce project.

## Material distributed in this source repository

| Material and repository scope | Applicable license | Attribution and full text |
| --- | --- | --- |
| The eleven Automations source archives selected in `components.lock.json` | MIT | Copyright 2026 p-keminer. [Complete license](LICENSES/Automations-MIT.txt); [source repository](https://github.com/p-keminer/Automations). This companion applies to all eleven archives, including their original payload, manifests and documentation. |
| `deployment/tor/tor-archive-keyring.gpg` | Public archive verification material; not original MIT project code | The Tor Project archive signing public key. [Fingerprint, SHA-256, source and scope](deployment/tor/NOTICE.txt). Downloaded Tor packages retain their package-specific copyright and license notices. |
| `deployment/remote/GUACAMOLE-2136.patch`, `GUACAMOLE-2148.patch`, `GUACAMOLE-2182.patch` | Apache-2.0 | Apache Guacamole / The Apache Software Foundation and the patch authors. [License](LICENSES/Apache-2.0.txt), [upstream NOTICE](LICENSES/Guacamole-NOTICE.txt); individual authors and revisions below. |
| `deployment/remote/xfdesktop-current-geometry.patch` | GPL-2.0-or-later | Xfce / XFDesktop authors and local adaptation by p-keminer. [GPL version 2 text](LICENSES/GPL-2.0.txt), [copyright and change notice](LICENSES/XFDesktop-NOTICE.txt). The later-version permission comes from the source header. |
| `builder/assets/icons/*.svg` | ISC; applicable Feather-derived icons also retain MIT notices | Lucide Icons and Contributors; Cole Bemis for the Feather-derived icons identified in the [complete adjacent license](builder/assets/icons/LICENSE). |
| `deployment/guacamole-ui/resources/icons/*.svg` and the Lucide clipboard geometry embedded in `resources/shortcuts.js` | ISC; applicable Feather-derived icons also retain MIT notices | [Adjacent icon licenses](deployment/guacamole-ui/resources/icons/LICENSE) and [resource provenance](deployment/guacamole-ui/resources/NOTICE.txt). |
| `deployment/guacamole-ui/resources/fonts/IBMPlexSans-Medium.woff2` and `IBMPlexSans-SemiBold.woff2` | OFL-1.1 | Copyright 2017 IBM Corp.; reserved font name “Plex”. [Complete adjacent font license](deployment/guacamole-ui/resources/fonts/LICENSE.txt). |

The banner at `builder/assets/banner.png` was supplied by the project
maintainer. The project's MIT grant covers its original artwork; it does not
grant rights in any third-party product name or trademark depicted in it.

## Guacamole patch provenance

The three patch files are retained unchanged; the adjacent `.txt` files
identify their source, SHA-256, application order and purpose. Adding these
license companions on 2026-10-20 does not change the patch contents.

- `GUACAMOLE-2136`: Michael Jumper, commit
  [`c3c4685be6bc528870f2c2fe55e071df339280f3`](https://github.com/apache/guacamole-server/commit/c3c4685be6bc528870f2c2fe55e071df339280f3),
  C23 const-correctness fix. [Local provenance](deployment/remote/GUACAMOLE-2136.txt).
- `GUACAMOLE-2182`: Nick Couchman (Virtually Nick), commits
  [`309971b2113b0e7692eeb25e3f0cd6c233d25670`](https://github.com/apache/guacamole-server/commit/309971b2113b0e7692eeb25e3f0cd6c233d25670)
  and [`14154e81f7c2390b6e64cb597aece0408037fbc1`](https://github.com/apache/guacamole-server/commit/14154e81f7c2390b6e64cb597aece0408037fbc1),
  glibc compatibility fixes. [Local provenance](deployment/remote/GUACAMOLE-2182.txt).
- `GUACAMOLE-2148`: Brandon Bloom, proposed commit
  [`da7a4e064da78dc019c511c7bc535bda5c8d4944`](https://github.com/brandonbloom/guacamole-server/commit/da7a4e064da78dc019c511c7bc535bda5c8d4944),
  defers VNC resizing until the connection exists. This proposal was not merged
  as of the local review on 2026-10-18. [Local provenance](deployment/remote/GUACAMOLE-2148.txt).

## XFDesktop adaptation

The local geometry patch modifies GPL-2.0-or-later XFDesktop source and is
distributed under that license, **not MIT**. Its provenance and changes are
documented in [XFDesktop-NOTICE.txt](LICENSES/XFDesktop-NOTICE.txt) and
[the rebuild instructions](deployment/remote/xfdesktop-current-geometry.txt).
Keeping this separate patch alongside an independent Builder does not
relicense the upstream code under the Builder's MIT license.

## Downloaded software and optional components

Kali Linux images, APT packages, firmware, Guacamole and Tomcat archives are
downloaded separately and are not included in this source repository. Their
individual licenses continue to apply. The Builder's MIT license does not
grant permissions beyond those upstream licenses.

- Guacamole and Tomcat use Apache-2.0, with their release-specific subcomponent
  notices. The Builder retains the downloaded LICENSE/NOTICE files; Guacamole
  server notices are also installed under
  `/usr/share/doc/pi4-guacamole-server/`.
- The modified XFDesktop binary is built locally. Its full original source
  archive, patch, GPL text, build recipe and provenance are retained under
  `/usr/share/doc/pi4-xfdesktop/` in the locally generated image.
- Kali packages and firmware retain the license/copyright information supplied
  with their packages. They are not all covered by a single project license.
- Selected Automations archives are separate components with their own
  manifests and licensing. Selection in the Builder does not change those
  terms.

This project's publication scope is the Builder, templates, tests and
documentation. A future distribution of compiled software or complete modified
images requires a separate review of the licenses, corresponding-source
requirements and branding applicable to that release. A Builder source release
alone is not such a review.

## Trademarks and independence

KALI LINUX™ is a trademark of OffSec. Apache®, Apache Guacamole™ and Apache
Tomcat™ are trademarks of The Apache Software Foundation. Raspberry Pi is a
trademark of Raspberry Pi Ltd. Linux® is the registered trademark of Linus
Torvalds. Other names and marks belong to their respective owners. References
identify supported upstream software and hardware; they do not imply approval,
certification, affiliation or sponsorship.

Software licenses and trademark permissions are separate. This repository's
MIT license does not grant trademark rights or permission to present a
modified image as an official Kali Linux release.

- [Kali Linux trademark policy](https://www.kali.org/docs/policy/trademark/)
- [Kali Linux license agreement](https://www.kali.org/docs/policy/eula/EULA.txt)
- [Apache trademark policy](https://www.apache.org/foundation/marks/)
