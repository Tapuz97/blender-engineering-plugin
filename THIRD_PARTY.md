# Upstream material

The plugin icon is a geometric adaptation of the original artwork. The original combines the Blender silhouette with the Model Context Protocol mark in orange (`#FF7628`) and blue (`#147EAE`). Source vectors from theSVG: [Blender](https://thesvg.org/icon/blender) and [Model Context Protocol](https://thesvg.org/icon/model-context-protocol).

The unchanged Blender Lab client bundle in `vendor/blender-1.0.3.mcpb` is the runtime this plugin launches. SHA-256: `d6fe04dd17767f7c7fb452142f1f0e6787db575db49f3976a166142683b5b97e`. The archive manifest declares GPL-3.0-or-later. The Blender Lab source headers credit the Blender Authors. See the [GPL license](vendor/licenses/GPL-3.0.txt), the [v1.0.3 release](https://projects.blender.org/lab/blender_mcp/releases/tag/v1.0.3) and [corresponding source](https://projects.blender.org/lab/blender_mcp/src/commit/2cea8d566dde07fbac28a61d698909d69724e853).

The bundle contains excerpts of the [Blender Manual](https://docs.blender.org/manual/en/latest/) by the Blender Documentation Team, licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) or later except where otherwise stated, along with Blender Python API reference material and its original notices.

Use the separate `mcp-1.0.3.zip` Blender extension from the same release in Blender. SHA-256 of the locally inspected installation ZIP: `a7a9da816192502e5a0a202a396444e266b47d8fc4f74ad4698048bd43040707`. The client bundle and Blender extension perform different jobs.

The engineering skills, measurement helpers, revision helper and launcher in this repository were written for this plugin. Third-party add-ons used in testing are installed separately, under their publishers' own terms.
On Windows, the launcher applies one compatibility change to the extracted runtime copy of `blmcp/tools_helpers/blender_cli.py`. Background Blender gets `stdin=subprocess.DEVNULL` so it cannot stall on the MCP transport input. The upstream archive itself is byte-identical to the supplied file.

The monitor's design process used [Unslop](https://heydamir.design/unslop) by Damir Sokolovsky, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

The self-contained 3D workspace includes Three.js, React, Lucide and the MCP Apps SDK. The build embeds license notices for bundled packages in the `licenses` template in [the viewer](app/dist/index.html). Exact dependency versions are in [app/package-lock.json](app/package-lock.json).

The Windows monitor uses the installed Microsoft Edge WebView2 Runtime. The x86, x64 and ARM64 loaders in `vendor/webview2/` are unmodified, Microsoft-signed DLLs from [Microsoft.Web.WebView2 1.0.4402.50](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.4402.50). See the [SDK license](vendor/licenses/WebView2-LICENSE.txt) and [third-party notices](vendor/licenses/WebView2-NOTICE.txt).
