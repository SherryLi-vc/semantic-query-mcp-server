import uuid
from contextlib import contextmanager


@contextmanager
def temporary_collection(client, *, vectors_config, sparse_vectors_config):
    name = "sq_" + uuid.uuid4().hex
    created = False
    try:
        result = client.create_collection(
            collection_name=name,
            vectors_config=vectors_config,
            sparse_vectors_config=sparse_vectors_config,
        )
        if result is not True:
            raise RuntimeError("collection creation was not confirmed")
        created = True
        yield name
    finally:
        try:
            if created:
                result = client.delete_collection(collection_name=name)
                if result is not True:
                    raise RuntimeError("collection deletion was not confirmed")
        finally:
            client.close()
