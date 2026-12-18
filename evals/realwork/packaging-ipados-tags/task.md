On an iPad, Python's `platform.system()` can return `"iPadOS"` instead of `"iOS"`. When it does, `packaging.tags.platform_tags()` doesn't give any of the iOS platform tags, so installers looking for iOS wheels find none.

`platform_tags()` should treat `"iPadOS"` the same as `"iOS"`.
