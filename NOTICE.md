# Attribution

PR Visual builds on Stefan Schimanski’s [Visual Review 0.2.0](https://github.com/sttts/skills/tree/d8ffe2aa082efc694a9512d0a7c79db2235cd8f0/plugins/visual-review). Its [plugin manifest](https://github.com/sttts/skills/blob/d8ffe2aa082efc694a9512d0a7c79db2235cd8f0/plugins/visual-review/.codex-plugin/plugin.json) declares MIT. The skill workflow, unified diff parser, evidence validation and offline rendering approach are adapted for PR Visual. See [LICENSE](LICENSE).

The interface design draws on [PR Review Skill](https://github.com/robert-northmind/pr-review-skill), [Review Walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough), [Two-Pass Review](https://github.com/irodion/two-pass-review) and [Review Helper](https://github.com/antoinebou12/ReviewHelper). Their source files are not bundled.

The bundled graph libraries and [Marked](https://github.com/markedjs/marked) carry individual license notices beside their distributions. Generated reports retain these notices.
