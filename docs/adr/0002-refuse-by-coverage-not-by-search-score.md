# 2. Decide refusals by word coverage, not by search score

Status: accepted

## Context

A search always returns something. For "What is the wifi password?" the best passage is still the best of many bad ones, so the service needs a rule to say that the documents do not contain an answer.

The scores at hand do not answer that question:

- Reciprocal rank fusion only knows positions. First place scores the same for a perfect match and for a hopeless one.
- BM25 scores have no upper limit, and they change with the length of the question and the size of the collection.

## Decision

Each passage gets a *support* value between 0 and 1: the share of the question's words that it contains, where rare words weigh more. Words that occur nowhere in the documents get the highest weight, so one unknown word pulls the value down strongly.

Below 0.6 the local provider is not asked. The value was chosen on 18 development questions, where it fell between the highest unanswerable one (0.56) and the answerable ones that worked (0.81 and above). The test questions were not used to choose it.

For Claude the limit is 0.25. The model reads the passages and can refuse by itself, so the check only stops hopeless questions before they cost money. In addition, an answer without any citation is reported as "not in the documents", whatever its text says.

## Consequences

- The number can be explained to a user: "81 percent of your question was found in one passage".
- It measures words and not meaning. "What temperature is the freezer?" is refused although the handbook says "set to minus 20 degrees", because the word temperature is missing there. Refusing a good question was judged better than answering a bad one.
- It can be fooled the other way: "What is the name of the station lead?" has full coverage, although no name is given.
- The evaluation reports both kinds of error.
