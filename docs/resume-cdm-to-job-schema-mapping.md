# Resume CDM to job schema mapping

| Job schema field | Resume CDM evidence | Current use |
| --- | --- | --- |
| Required/preferred skill and importance | `skills[].canonical_name` and `skills[].evidence[]` | Existing explicit mention coverage; matched rows retain page/offset evidence |
| Source wording and requirement kind | Job description and recruiter `JobRequirement` | Exact source wording is retained and fed to existing matcher |
| TF-IDF context | Resume extracted/cleaned page text | Existing independent lexical similarity signal |
| Experience, education, certification, responsibility text | Existing CDM sections when available | Schema preserves explicit job text; comparison remains disabled/not evaluable |
| Resume source fingerprint and revision | Immutable `CDMSnapshot` | Stored on each matching analysis when a snapshot exists |

Unrecognized job terms remain in the schema with `canonical_name: null` and `supported: false`; they do not silently disappear or count as skill matches. Aliases are restricted to taxonomy-approved aliases. Resume fields that are absent are unknown, not negative evidence.
