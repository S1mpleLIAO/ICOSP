import json

from icosp.core.errors import ApiError
from icosp.modules.assets.model_registry import embed
from .content import terms
from .service import many, one


def retrieve(conn, kb, request):
    overrides = request.model_dump(exclude_unset=True, exclude={"query"})
    options = {**kb, **{k: v for k, v in overrides.items() if v is not None or k == "score_threshold"}}
    mode = options["mode"]
    weight = options["semantic_weight"]
    use_vector = mode == "vector" or (mode == "hybrid" and weight > 0)
    use_text = mode == "fulltext" or (mode == "hybrid" and weight < 1)
    params = {"kb": kb["id"], "generation": kb["generation"], "k": options["top_k"],
              "threshold": options["score_threshold"] or 0, "weight": options["semantic_weight"]}
    source = """
        FROM kb_chunk c JOIN kb_document d ON d.id=c.document_id
        JOIN kb_upload u ON u.id=d.upload_id
        WHERE d.kb_id=:kb AND d.enabled AND d.status='ready' AND c.generation=:generation
    """
    if mode != "fulltext" and not kb["model_id"]:
        raise ApiError(422, "KNOWLEDGE_MODEL_REQUIRED", "该知识库未配置嵌入模型")
    if use_vector:
        dimension = one(conn, "SELECT public.vector_dims(c.embedding) AS dim " + source +
                        " AND c.embedding IS NOT NULL LIMIT 1", **params)
        if dimension is None:
            return {"items": [], "mode": mode}
        vector = embed(kb["owner_id"], kb["model_id"], [request.query], conn=conn)[0]
        if len(vector) != dimension["dim"]:
            raise ApiError(409, "KNOWLEDGE_DIMENSION_CHANGED", "模型向量维度与索引不一致，请检查模型")
        params["vec"] = json.dumps(vector)
    semantic = "greatest(0,least(1,1-(c.embedding OPERATOR(public.<=>) cast(:vec AS public.vector))))"
    lexical = "0.0"
    if use_text:
        normalized = terms(request.query, query=True)
        if normalized:
            params["query"] = normalized
            lexical = "least(1,ts_rank_cd(c.terms,to_tsquery('simple',:query))*5)"
            if not use_vector:
                source += " AND c.terms @@ to_tsquery('simple',:query)"
        elif not use_vector:
            return {"items": [], "mode": mode}
    if use_vector and use_text:
        score = f"({semantic})*:weight+({lexical})*(1-:weight)"
    else:
        score = semantic if use_vector else lexical
    rows = many(conn, f"""
        SELECT * FROM (
            SELECT d.id AS document_id,u.filename,c.generation,c.position,c.content AS text,c.chapter,c.page,
                   {score} AS score {source}
        ) scored WHERE score >= :threshold ORDER BY score DESC,document_id,position LIMIT :k
    """, **params)
    return {"items": rows, "mode": mode}


def context(conn, kb, doc_id, position, generation):
    document = one(conn, """
        SELECT u.filename FROM kb_document d JOIN kb_upload u ON u.id=d.upload_id
        WHERE d.kb_id=:kb AND d.id=:doc AND d.enabled AND d.status='ready'
    """, kb=kb["id"], doc=doc_id)
    unavailable = ApiError(404, "KNOWLEDGE_CONTEXT_UNAVAILABLE", "该片段或来源文档不可用")
    if document is None:
        raise unavailable
    if kb["generation"] != generation:
        raise ApiError(409, "KNOWLEDGE_GENERATION_CHANGED", "知识库索引已更新，请重新检索")
    rows = many(conn, """
        SELECT position,chapter,page,content AS text FROM kb_chunk WHERE document_id=:doc AND generation=:generation
        AND position BETWEEN :first AND :last ORDER BY position
    """, doc=doc_id, generation=generation, first=position-1, last=position+1)
    if not any(row["position"] == position for row in rows):
        raise unavailable
    return {**document, "document_id": doc_id, "generation": generation, "position": position, "chunks": rows}
