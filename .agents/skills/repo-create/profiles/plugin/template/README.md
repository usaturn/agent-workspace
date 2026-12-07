# {{name}}

`{{repo}}` is the source repository for the `{{name}}` ResoLoop plugin.

- `resoloop-plugin.json` declares the plugin, command, skill, and recipe.
- `bin/plugin-command` prints a greeting and the arguments it receives.
- `skills/plugin-guide/` describes how to use the plugin.
- `recipes/card.json` defines the `{{name}}:card` UIX recipe.

## Package contents

Installing from a Git URL includes the entire tree of the selected commit. Installing from a local checkout includes tracked files and untracked files that Git does not ignore. `.gitignore` keeps workspace-only files and generated files out of the local package as long as they are not tracked. Put skills you want to distribute in `skills/`, not `.agents/skills/`.

## Verify and install

Use ResoLoop 0.2.0 or later with plugin support. The command is a POSIX `sh` script and does not run on Windows.

Run `{{verify}}` from this checkout. To install, run one of these commands from a ResoLoop project outside this checkout:

```sh
resoloop plugin install <this checkout>
resoloop plugin install <git URL> --ref <commit>
```

To update, run `resoloop plugin remove {{name}} --yes` and then install again. Removing the plugin also deletes its `data/` directory.

See the upstream [plugin documentation](https://github.com/usaturn/resoloop/blob/main/docs/PLUGINS.md) for how to add recipes and tools.
