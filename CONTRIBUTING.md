# Contribution Requirements

## 1. Language

English is the required language for all project-related communications and contributions, including:

- Issues and issue comments.
- Pull Requests, including titles, descriptions, and comments.
- Discussions and discussion comments.
- Commit messages.
- Code reviews and review comments.
- General project-related communications.

Exceptions are permitted for files whose purpose inherently requires other languages, including localization and internationalization resources, translated documentation, and other language-specific project assets.

Contributors may include non-English content in such files where appropriate. These exceptions do not extend to general project communications or commit messages.

## 2. Developer Certificate of Origin (DCO)

Every commit submitted to this repository, including every commit contained in a Pull Request, must include a valid DCO sign-off.

Each commit must contain a `Signed-off-by` trailer in its commit message, following this format:

```text
Signed-off-by: Full Name <email@example.com>
```

The sign-off must comply with the [Developer Certificate of Origin (DCO)](https://developercertificate.org/).

The sign-off email address must match the commit author's email address.

Commits without a valid DCO sign-off will not be accepted.

Contributors can use Git's `-s` option to automatically add the required sign-off:

```bash
git commit -s -m "Your commit message"
```

## 3. Commit Signing

Every commit submitted to this repository must have a valid cryptographic signature recognized by GitHub as **Verified**.

The following signature methods are accepted:

- GPG signatures.
- SSH signatures.

The signing key must be properly registered with the contributor's GitHub account, and GitHub must successfully verify the commit signature.

Only commits displaying the exact **Verified** status on GitHub are accepted.

The following statuses are not accepted:

- Unsigned.
- Unverified.
- Partially verified.
- Invalid or unverifiable signatures.

Commits signed using methods other than GPG or SSH are not accepted under this policy.

## 4. Pull Request Requirements

Every Pull Request submitted to this repository must comply with all applicable contribution requirements.

### 4.1. Language Requirements

Pull Request titles, descriptions, comments, and review discussions must be written in English.

### 4.2. Commit Requirements

Every individual commit included in a Pull Request must independently satisfy both of the following requirements:

1. Include a valid DCO sign-off as specified in Section 2.
2. Have a valid GPG or SSH signature displaying the exact **Verified** status on GitHub, as specified in Section 3.

These requirements apply to all commits in the Pull Request, regardless of their position in the commit history or the number of contributors involved.

A Pull Request containing even one commit that fails either requirement is not eligible for merging.

Adding a compliant commit does not resolve non-compliance in earlier commits. Contributors must correct or replace non-compliant commits before the Pull Request can be merged.

### 4.3. Updates and Reviews

These requirements remain in effect throughout the entire Pull Request lifecycle.

Any new commits pushed to an existing Pull Request must satisfy the same requirements.

A Pull Request must remain compliant with all applicable requirements before it can be merged, regardless of review approval or other successful status checks.

## 5. Enforcement

These requirements apply equally to all contributors, including repository maintainers.

Every commit intended to become part of the repository's history must satisfy both the DCO and commit-signing requirements before being merged.

Pull Requests that do not satisfy these requirements will not be merged.

Repository maintainers are responsible for ensuring that the requirements are consistently enforced through repository settings, automated checks, and code review procedures.

Exceptions, if any, must be explicitly authorized by the repository maintainers.

No contributor is exempt from these requirements unless an explicit exception has been granted.
